"""Tratamento da voz: tom, corpo e acabamento, tudo na memória.

O tom é mudado com TD-PSOLA: o som é cortado em ciclos da própria voz, que
são reposicionados mais afastados. Assim a voz fica mais grave sem ficar
lenta. Uma parte pequena da mudança ("corpo") desloca também o timbre, o
que dá a impressão de um peito maior.
"""

import numpy as np

from scipy.signal import butter, lfilter, resample_poly, sosfilt

TOM_MINIMO, TOM_MAXIMO = 65, 260   # faixa de uma voz masculina, em Hz


# TOM

def medir_tom(audio, taxa, passo=0.005):
    """Tom da voz em Hz a cada `passo` segundos. Zero onde não há voz."""
    salto = int(taxa * passo)
    janela = int(taxa * 0.04)
    menor, maior = int(taxa / TOM_MAXIMO), int(taxa / TOM_MINIMO)

    grave = sosfilt(butter(2, 900, "lowpass", fs=taxa, output="sos"), audio)
    cheio = np.pad(grave, (janela // 2, janela // 2 + maior))
    quadros = np.lib.stride_tricks.sliding_window_view(
        cheio, janela + maior
    )[::salto][:len(audio) // salto + 1]

    # Autocorrelação normalizada de todos os quadros de uma vez
    n = 1 << int(np.ceil(np.log2(2 * janela + maior)))
    base = quadros[:, :janela]
    correlacao = np.fft.irfft(
        np.conj(np.fft.rfft(base, n)) * np.fft.rfft(quadros, n), n
    )[:, :maior + 1]
    energia = np.cumsum(np.pad(quadros ** 2, ((0, 0), (1, 0))), axis=1)
    energias = energia[:, janela:janela + maior + 1] - energia[:, :maior + 1]
    normal = correlacao / np.sqrt(energias[:, :1] * energias + 1e-9)

    faixa = normal[:, menor:maior + 1]
    # Leve preferência por períodos curtos evita errar uma oitava para baixo
    faixa = faixa - np.linspace(0, 0.08, faixa.shape[1])
    escolha = faixa.argmax(axis=1)
    forca = faixa[np.arange(len(faixa)), escolha]
    volume = np.sqrt(energias[:, 0] / janela)

    tom = np.where(
        (forca > 0.55) & (volume > 0.02 * (volume.max(initial=0) + 1e-9)),
        taxa / (escolha + menor), 0.0
    )

    return _alisar(tom), salto


def _alisar(tom):
    """Tira saltos isolados com uma mediana de 5 pontos."""
    if len(tom) < 5:
        return tom

    vizinhos = np.lib.stride_tricks.sliding_window_view(np.pad(tom, 2, "edge"), 5)

    return np.where(tom > 0, np.median(vizinhos, axis=1), 0.0)


def _marcar_ciclos(audio, taxa, tom, salto):
    """Posição do pico de cada ciclo da voz (e a cada 6 ms onde não há voz)."""
    grave = sosfilt(butter(2, 700, "lowpass", fs=taxa, output="sos"), audio)
    sinal = 1 if abs(grave.max(initial=0)) >= abs(grave.min(initial=0)) else -1
    grave = grave * sinal

    marcas, periodos, sonoros = [], [], []
    posicao, sem_voz = 0, int(taxa * 0.006)
    anterior = False

    while posicao < len(audio):
        f = tom[min(posicao // salto, len(tom) - 1)]

        if f <= 0:
            marcas.append(posicao)
            periodos.append(sem_voz)
            sonoros.append(False)
            posicao += sem_voz
            anterior = False
            continue

        periodo = int(taxa / f)
        # No começo de um trecho com voz procura num ciclo inteiro; depois,
        # só perto de onde o próximo pico deve estar
        folga = periodo // 5 if anterior else periodo // 2
        inicio = max(posicao - folga, marcas[-1] + 1 if marcas else 0)
        trecho = grave[inicio:posicao + folga + 1]

        if len(trecho):
            posicao = inicio + int(trecho.argmax())

        marcas.append(posicao)
        periodos.append(periodo)
        sonoros.append(True)
        posicao += periodo
        anterior = True

    return np.array(marcas), np.array(periodos), np.array(sonoros)


def mudar_tom(audio, taxa, semitons):
    """Muda o tom sem mudar a duração nem o timbre."""
    if abs(semitons) < 0.05 or len(audio) < taxa // 20:
        return audio

    tom, salto = medir_tom(audio, taxa)
    marcas, periodos, sonoros = _marcar_ciclos(audio, taxa, tom, salto)
    fator = 2 ** (semitons / 12)

    margem = int(periodos.max()) + 1
    entrada = np.pad(audio, margem)
    saida = np.zeros(len(audio) + 2 * margem)
    peso = np.zeros_like(saida)
    janelas = {}
    posicao = float(marcas[0])

    while posicao < len(audio):
        i = int(np.searchsorted(marcas, posicao))

        if i == len(marcas) or (
            i > 0 and posicao - marcas[i - 1] < marcas[i] - posicao
        ):
            i -= 1

        p = int(periodos[i])

        if p not in janelas:
            janelas[p] = np.hanning(2 * p + 1)

        janela = janelas[p]
        origem = marcas[i] + margem
        destino = int(posicao) + margem
        saida[destino - p:destino + p + 1] += (
            entrada[origem - p:origem + p + 1] * janela
        )
        peso[destino - p:destino + p + 1] += janela
        posicao += p / fator if sonoros[i] else p

    # Compensa só a sobreposição; não amplifica os vales entre ciclos
    saida /= np.maximum(peso, 0.7)

    return saida[margem:margem + len(audio)]


# TIMBRE

def _filtro(tipo, taxa, frequencia, ganho_db, q=0.8):
    """Equalizador (fórmulas de Robert Bristow-Johnson)."""
    a = 10 ** (ganho_db / 40)
    w = 2 * np.pi * frequencia / taxa
    cos, alfa = np.cos(w), np.sin(w) / (2 * q)

    if tipo == "pico":
        b = [1 + alfa * a, -2 * cos, 1 - alfa * a]
        d = [1 + alfa / a, -2 * cos, 1 - alfa / a]
    else:
        s = 1 if tipo == "graves" else -1
        r = 2 * np.sqrt(a) * alfa
        b = [a * ((a + 1) - s * (a - 1) * cos + r),
             s * 2 * a * ((a - 1) - s * (a + 1) * cos),
             a * ((a + 1) - s * (a - 1) * cos - r)]
        d = [(a + 1) + s * (a - 1) * cos + r,
             -s * 2 * ((a - 1) + s * (a + 1) * cos),
             (a + 1) + s * (a - 1) * cos - r]

    return np.array([*b, *d]) / d[0]


def equalizar(audio, taxa, graves, presenca):
    secoes = [
        *butter(2, 55, "highpass", fs=taxa, output="sos"),   # tira o ronco
        _filtro("graves", taxa, 150, graves),
        _filtro("pico", taxa, 350, -graves * 0.35, 1.0),     # evita som abafado
        _filtro("pico", taxa, 3000, presenca, 0.9),          # dicção
    ]

    return sosfilt(np.array(secoes), audio)


def _envelope(audio, taxa, tempo):
    c = np.exp(-1 / (taxa * tempo))

    return np.sqrt(np.maximum(lfilter([1 - c], [1, -c], audio ** 2), 1e-12))


def controlar_sibilos(audio, taxa, limite=0.45):
    """De-esser: abaixa os "s" só quando eles passam do resto da voz."""
    agudos = sosfilt(butter(2, 5200, "highpass", fs=taxa, output="sos"), audio)
    proporcao = _envelope(agudos, taxa, 0.004) / (
        _envelope(audio, taxa, 0.03) + 1e-3
    )
    ganho = np.minimum(1, limite / np.maximum(proporcao, 1e-6))

    return audio - agudos * (1 - ganho)


def comprimir(audio, taxa, limite_db=-24, razao=2.5):
    """Aproxima os trechos baixos dos altos: a voz fica mais presente."""
    nivel = 20 * np.log10(_envelope(audio, taxa, 0.012))
    excesso = np.maximum(nivel - limite_db, 0)

    return audio * 10 ** (-excesso * (1 - 1 / razao) / 20)


def aquecer(audio, quantidade):
    """Saturação leve: acrescenta harmônicos que encorpam a voz."""
    if quantidade <= 0:
        return audio

    forca = 1 + 3 * quantidade

    return (1 - quantidade) * audio + quantidade * np.tanh(audio * forca) / forca ** 0.5


def ambiente(audio, taxa, reverberacao, textura):
    """Reflexos curtos (sala) e uma dobra quase inaudível (textura)."""
    if reverberacao <= 0 and textura <= 0:
        return audio

    cauda = int(taxa * 0.12) if reverberacao > 0 else int(taxa * 0.02)
    saida = np.pad(audio, (0, cauda))
    seco = sosfilt(butter(1, [250, 4200], "bandpass", fs=taxa, output="sos"), audio)

    for atraso, ganho in ((0.019, 0.7), (0.031, 0.5), (0.047, 0.36),
                          (0.071, 0.24), (0.103, 0.15)):
        if reverberacao > 0:
            d = int(taxa * atraso)
            saida[d:d + len(seco)] += seco * ganho * reverberacao

    if textura > 0:
        d = int(taxa * 0.0065)
        saida[d:d + len(seco)] += seco * textura

    return saida


def nivelar(audio, volume):
    """Mesmo volume em todas as frases, sem estourar os picos."""
    ativo = audio[np.abs(audio) > 0.01]

    if not len(ativo):
        return audio

    audio = audio * (0.16 * volume / np.sqrt(np.mean(ativo ** 2)))
    alto = np.abs(audio) > 0.7
    # Limitador suave: só age acima de 0,7 e nunca chega a 1
    audio[alto] = np.sign(audio[alto]) * (
        0.7 + 0.28 * np.tanh((np.abs(audio[alto]) - 0.7) / 0.28)
    )

    return audio


def tratar(audio, taxa, perfil):
    """Aplica um perfil de voz. `audio` em float, de -1 a 1."""
    audio = np.asarray(audio, dtype=np.float64)

    if perfil.get("natural"):
        return nivelar(audio, perfil["volume"]).astype(np.float32)

    corpo = perfil["tom"] * perfil["corpo"]
    audio = mudar_tom(audio, taxa, perfil["tom"] - corpo)

    if abs(corpo) >= 0.05:
        # A síntese já saiu mais rápida na mesma medida (ver voz.py)
        audio = resample_poly(audio, *_fracao(2 ** (-corpo / 12)))

    audio = nivelar(audio, 1.0)
    intensidade = perfil["efeitos"] / 100
    audio = equalizar(audio, taxa, perfil["graves"], perfil["presenca"])
    audio = controlar_sibilos(audio, taxa)
    audio = comprimir(audio, taxa)
    audio = aquecer(audio, 0.5 * intensidade)
    audio = ambiente(audio, taxa, perfil["reverberacao"] / 100, 0.35 * intensidade)

    return nivelar(audio, perfil["volume"]).astype(np.float32)


def _fracao(razao, base=200):
    return round(base * razao), base


# Duração real da fala do Piper para cada length_scale (medida com a voz Faber).
# Não é proporcional, porque ele arredonda a duração de cada som.
_ESCALAS = (0.55, 0.65, 0.75, 0.85, 0.95, 1.0, 1.1, 1.25, 1.4)
_DURACOES = (0.65, 0.74, 0.841, 0.929, 0.985, 1.0, 1.028, 1.119, 1.22)


def escala_da_sintese(perfil):
    """length_scale para o resultado final sair na velocidade pedida."""
    duracao = 1 / perfil["velocidade"]

    if not perfil.get("natural"):
        acima, abaixo = _fracao(2 ** (-perfil["tom"] * perfil["corpo"] / 12))
        duracao *= abaixo / acima

    return float(np.interp(duracao, _DURACOES, _ESCALAS))
