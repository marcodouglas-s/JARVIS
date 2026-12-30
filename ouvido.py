"""Escuta: percebe quando alguém fala, quando termina e o que foi dito.

- Em espera, procura o "Jarvis" só neste PC, enquanto a pessoa ainda fala.
- Na conversa, transcreve já na primeira pausa e confirma em seguida se a
  pessoa terminou. Se ela continuar, a transcrição antecipada é descartada.
- Enquanto o Jarvis fala, presta atenção em "pare", "chega" e no nome dele.
"""

import io
import threading
import time

from collections import deque
from concurrent.futures import Future

import numpy as np

from scipy.io import wavfile

import nuvem
import voz

from detector import CERTEZA, DUVIDA, Detector

from audio import DURACAO_BLOCO, Microfone, SemMicrofone, procurar_de_novo
from config import MODELO_OUVIDO, ajustes
from eco import Cancelador
from texto import eh_interrupcao, normalizar, parece_incompleta

JANELA_VOZ = 1.2              # trecho analisado para saber se há voz, em segundos
PAUSA_ANTECIPAR = 0.3         # pausa em que a transcrição começa
PAUSA_LONGA = 1.2             # tolerância quando a frase parece incompleta
MAXIMO_FALA = 30
ESPERA_PEDIDO = 5             # depois do "Hey, Jarvis", quanto esperar pelo pedido
PERTO_DO_PICO = 0.22          # abaixo disto do volume da pessoa, é o fundo falando
FALA_CURTA = 6                # só antecipa a transcrição até este tamanho
PRIMEIRA_BUSCA = 0.75         # procura o "Jarvis" depois deste tempo de fala
OUTRAS_BUSCAS = 2.5           # e de tanto em tanto, se a fala continuar

# O Whisper acerta mais quando recebe exemplos do que costuma ser dito. Sem
# isso, "chega" e "espere" saem errados na maioria das vezes.
DICA_CHAMADO = "Jarvis."
DICA_INTERROMPER = ("Jarvis, pare. Chega. Silêncio. Pode parar. Espere. "
                    "Deixa pra lá.")

_modelo = None
_trava_modelo = threading.Lock()


class Fala:
    """O que foi ouvido, com os momentos para medir a resposta."""

    def __init__(self, texto, chamou, momentos):
        self.texto = texto
        self.chamou = chamou
        self.momentos = momentos


def em_paralelo(funcao, *dados):
    """Roda em segundo plano e devolve um Future. Não segura o desligamento."""
    futuro = Future()

    def rodar():
        if not futuro.set_running_or_notify_cancel():
            return
        try:
            futuro.set_result(funcao(*dados))
        except BaseException as erro:
            futuro.set_exception(erro)

    threading.Thread(target=rodar, daemon=True).start()

    return futuro


# TRANSCRIÇÃO

def carregar():
    global _modelo

    if _modelo:
        return

    from faster_whisper import WhisperModel

    opcoes = dict(
        device="cpu", compute_type="int8",
        cpu_threads=int(ajustes["escuta"]["threads"] or 0)
    )

    try:
        # Sem consultar a internet: abre rápido e funciona desconectado
        _modelo = WhisperModel(MODELO_OUVIDO, local_files_only=True, **opcoes)

    except Exception:
        print("Baixando o reconhecimento de voz (só na primeira vez)...")
        _modelo = WhisperModel(MODELO_OUVIDO, **opcoes)

    # A primeira transcrição é mais lenta: gasta aqui, não com você
    transcrever_no_pc(np.zeros(16000, dtype=np.float32), filtrar=False)


def transcrever_no_pc(audio, beam_size=1, dica=DICA_CHAMADO,
                      filtrar=True):
    with _trava_modelo:
        segmentos, _ = _modelo.transcribe(
            audio,
            language="pt",
            beam_size=beam_size,
            temperature=0,
            vad_filter=filtrar,
            without_timestamps=True,
            initial_prompt=dica,
            condition_on_previous_text=False
        )

        return " ".join(s.text.strip() for s in segmentos).strip()


def empacotar(audio):
    """(bytes, nome, tipo) para enviar. Falas longas vão comprimidas.

    Em Opus, 15 segundos ocupam uns 50 KB em vez de 480 KB. Usa o PyAV, que
    já vem com o faster-whisper.
    """
    inteiros = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    arquivo = io.BytesIO()

    if len(audio) > 4 * 16000:
        try:
            import av

            with av.open(arquivo, "w", format="ogg") as saida:
                trilha = saida.add_stream("libopus", rate=16000, layout="mono")
                trilha.bit_rate = 32000
                quadro = av.AudioFrame.from_ndarray(
                    inteiros[np.newaxis, :], format="s16", layout="mono"
                )
                quadro.sample_rate = 16000

                for pacote in [*trilha.encode(quadro), *trilha.encode(None)]:
                    saida.mux(pacote)

            return arquivo.getvalue(), "fala.ogg", "audio/ogg"

        except Exception as erro:
            print(f"[enviando sem comprimir: {erro}]")
            arquivo = io.BytesIO()

    wavfile.write(arquivo, 16000, inteiros)

    return arquivo.getvalue(), "fala.wav", "audio/wav"


def transcrever(audio):
    """A melhor transcrição disponível: Groq, se autorizado; senão, o PC."""
    if nuvem.disponivel():
        try:
            texto = nuvem.transcrever(*empacotar(audio))

            if texto:
                return texto

        except nuvem.SemNuvem as erro:
            print(f"[usando a transcrição do PC: {erro}]")

    return transcrever_no_pc(audio, beam_size=3, dica=None)


def trechos_com_voz(audio_16k):
    """[(início, fim)] em segundos. Distingue voz de ventilador, teclado..."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    return [
        (t["start"] / 16000, t["end"] / 16000)
        for t in get_speech_timestamps(audio_16k, VadOptions(
            min_speech_duration_ms=90, min_silence_duration_ms=100,
            speech_pad_ms=0
        ))
    ]


# ESCUTA

class Escuta:

    def __init__(self, foi_chamado, comando_fechado, ao_medir, ao_mudar, deve_parar):
        self.foi_chamado = foi_chamado
        self.comando_fechado = comando_fechado
        self.ao_medir = ao_medir
        self.ao_mudar = ao_mudar
        self.deve_parar = deve_parar
        self.microfone = Microfone(ajustes["escuta"]["microfone"])
        self._eco = Cancelador()
        self._lido_ate = None
        self._encaixe = None                  # como alinhar o tocado e o ouvido
        self._razoes = deque(maxlen=200)      # eco que sobrou / som tocado
        self._rigor = 2.0
        self._blocos = 0
        self._detector = None
        self._fundo = deque(maxlen=int(15 / DURACAO_BLOCO))   # volume do ambiente
        self._volume_da_pessoa = 0.0          # de quem costuma chamar o Jarvis

    # Microfone

    def ligar(self):
        self.microfone.ligar()

    def desligar(self):
        self.microfone.desligar()

    def recuperar(self):
        """Depois de uma falha: fecha tudo e procura os aparelhos de novo."""
        self.microfone.desligar()
        voz.cancelar()
        voz.fechar()
        procurar_de_novo()
        self.microfone.dispositivo = ajustes["escuta"]["microfone"]
        self.microfone.ligar()

    def _proximo(self):
        bloco, volume, momento, _ = self.microfone.ler()
        self.ao_medir(volume)

        return bloco, volume, momento

    def _voz_na_janela(self, blocos):
        """(quanto tempo de voz há na janela, há quanto tempo ela parou)."""
        audio = np.concatenate(blocos)
        trechos = trechos_com_voz(audio)

        if not trechos:
            return 0.0, len(audio) / 16000

        return (sum(fim - inicio for inicio, fim in trechos),
                len(audio) / 16000 - trechos[-1][1])

    # Quem está perto e quem está ao fundo

    def _volume_do_fundo(self):
        if len(self._fundo) < 20:
            return 0.0

        return float(np.percentile(self._fundo, 75))

    def _limite_para_comecar(self, minimo, em_conversa):
        """Volume que uma fala precisa ter para não ser conversa ao fundo."""
        limite = max(minimo, 1.8 * self._volume_do_fundo())

        if self._volume_da_pessoa:
            # Nunca exige mais do que metade do volume normal da pessoa
            limite = min(limite, max(minimo, 0.5 * self._volume_da_pessoa))

            if em_conversa:
                limite = max(limite, 0.35 * self._volume_da_pessoa)

        return limite

    def _limite_para_continuar(self, pico, minimo):
        """Abaixo deste volume, quem está falando já não é a pessoa."""
        limite = max(PERTO_DO_PICO * pico, 1.3 * self._volume_do_fundo())

        return max(minimo, min(limite, 0.5 * pico))

    # Ativação por "Hey, Jarvis"

    def por_detector(self):
        """O detector está em uso? Se os modelos faltarem, volta ao jeito antigo."""
        if ajustes["escuta"]["ativacao"] != "ei jarvis":
            return False

        if self._detector is None:
            try:
                self._detector = Detector()
            except Exception as erro:
                print(f"[sem o detector, usando a transcrição: {erro}]")
                self._detector = False

        return bool(self._detector)

    def aguardar_nome(self):
        """Espera o "Hey, Jarvis" e ouve o pedido. Não transcreve mais ninguém."""
        self._detector.zerar()
        blocos = deque(maxlen=int(6.0 / DURACAO_BLOCO))
        volumes = deque(maxlen=blocos.maxlen)
        lidos = duvida_em = comecou_em = conferido_em = 0
        marcadas = []                # quando conferir, depois de uma dúvida
        conferencia = None
        minimo = ajustes["escuta"]["limite_volume"]

        def procurar(parte):
            return self.foi_chamado(transcrever_no_pc(np.concatenate(parte)))

        while True:
            if self.deve_parar():
                return None

            bloco, volume, momento = self._proximo()
            blocos.append(bloco)
            volumes.append(volume)
            self._fundo.append(volume)
            lidos += 1
            certeza = self._detector.ouvir(bloco)

            if certeza >= CERTEZA:
                if conferencia is not None:
                    conferencia.cancel()
                # A detecção pode chegar quando o pedido rápido já começou,
                # ou acabou. Aproveita o áudio que já está na memória.
                return self.ouvir_pedido(list(blocos)[-40:], list(volumes)[-40:], 0)

            # Alguém perto do microfone começou a falar? Quem está ao fundo
            # não passa deste volume
            perto = sum(v > self._limite_para_comecar(minimo, False)
                        for v in list(volumes)[-6:]) >= 4

            if not perto:
                comecou_em = 0
            elif not comecou_em:
                comecou_em = lidos

            # Na dúvida, transcreve só esse trecho, aqui no PC. Confere duas
            # vezes, porque a dúvida pode surgir antes de o nome terminar
            duvida = certeza >= DUVIDA or comecou_em and lidos - comecou_em == 10

            if duvida and not marcadas and lidos - conferido_em > 30:
                conferido_em = lidos
                marcadas = [lidos + 6, lidos + 14]

            if marcadas and lidos >= marcadas[0] and conferencia is None:
                marcadas.pop(0)
                duvida_em = lidos
                conferencia = em_paralelo(procurar, list(blocos)[-36:])

            if conferencia and conferencia.done():
                if conferencia.result():
                    depois = lidos - duvida_em
                    quantos = min(len(blocos), depois + 40)
                    return self.ouvir_pedido(
                        list(blocos)[-quantos:], list(volumes)[-quantos:], depois)

                conferencia = None

    def ouvir_pedido(self, blocos=None, volumes=None, depois=0):
        """A pessoa já chamou: grava o que ela pedir.

        `depois`: quantos blocos do fim já vieram depois do nome.
        """
        self.ao_mudar("ouvindo")
        nuvem.aquecer()
        voz.abrir_saida()

        # O detector já autorizou a escuta. Aproveita a gravação anterior
        # para não exigir uma pausa artificial entre o nome e o pedido.
        inicio = time.perf_counter()
        blocos, volumes = blocos or [], volumes or []
        no_nome = len(blocos) - depois
        momento = inicio
        pico = float(np.percentile(volumes[-24:], 90)) if volumes else 0.0
        minimo = ajustes["escuta"]["limite_volume"]
        limite = max(minimo, 0.3 * max(pico, self._volume_da_pessoa))

        # Se já houve captura na ativação, grava até o fim da frase,
        # mesmo que não haja mais voz depois do instante da detecção.
        # Um chamado isolado vira o cumprimento normal do assistente.
        # Na interrupção sem buffer, ainda espera o começo do pedido.
        capturado = bool(blocos)
        while not capturado and sum(v > limite for v in volumes[no_nome:]) < 4:
            if self.deve_parar(gravando=True):
                return None

            if time.perf_counter() - inicio > ESPERA_PEDIDO:
                return None

            bloco, volume, momento = self._proximo()
            blocos.append(bloco)
            volumes.append(volume)

        return self._gravar(blocos[-90:], volumes[-90:], momento, True, minimo,
                            ajustes["escuta"]["fim_da_fala"],
                            ajustes["escuta"]["antecipar"], pico)

    # Conversa e espera

    def ouvir(self, espera=None):
        """Ouve uma fala inteira.

        Com `espera`: conversa em andamento, tudo é para o Jarvis.
        Sem `espera`: aguarda até alguém dizer "Jarvis".

        Devolve uma Fala, ou None se ninguém falou ou se `deve_parar()`.
        """
        em_conversa = espera is not None
        minimo = ajustes["escuta"]["limite_volume"]
        fim_da_fala = ajustes["escuta"]["fim_da_fala"]
        antecipar = ajustes["escuta"]["antecipar"]
        por_janela = int(JANELA_VOZ / DURACAO_BLOCO)
        inicio = time.perf_counter()
        janela = deque(maxlen=por_janela)
        volumes = deque(maxlen=por_janela)

        while True:
            # 1. Esperar alguém começar a falar
            while True:
                if self.deve_parar():
                    return None

                bloco, volume, momento = self._proximo()
                janela.append(bloco)
                volumes.append(volume)
                self._blocos += 1

                recentes = list(volumes)[-6:]
                limite = self._limite_para_comecar(minimo, em_conversa)
                perto = sum(v > limite for v in recentes) >= 3

                # O que passou sem ninguém chamar é o som do ambiente
                if len(volumes) == por_janela and not perto:
                    self._fundo.append(volume)

                acabou = em_conversa and time.perf_counter() - inicio > espera

                if acabou and not perto:
                    return None

                if self._blocos % 2 or not perto:
                    continue

                falado, parou_ha = self._voz_na_janela(janela)

                if falado >= 0.15 and parou_ha < 0.25:
                    break

                if acabou:
                    return None

            # 2. Gravar até a pessoa terminar
            fala = self._gravar(list(janela), list(volumes), momento, em_conversa, minimo,
                                fim_da_fala, antecipar)

            if fala is None or fala.chamou or em_conversa:
                return fala

            # Falaram, mas não com o Jarvis: continua esperando
            if fala.texto:
                print(f"[ignorado: {fala.texto}]")

            janela.clear()
            volumes.clear()

    def _gravar(self, blocos, volumes, momento, em_conversa, minimo, fim_da_fala,
                antecipar, pico=0.0):
        por_janela = int(JANELA_VOZ / DURACAO_BLOCO)
        comecou = momento - len(blocos) * DURACAO_BLOCO
        chamado = em_conversa
        busca = None                # procura do "Jarvis" em andamento
        inicio_busca = 0
        proxima_busca = len(blocos) + int(PRIMEIRA_BUSCA / DURACAO_BLOCO)
        antecipada = None           # transcrição em andamento
        parou = momento
        percebeu = momento
        tentativas = 0              # transcrições antecipadas nesta fala
        pausa = 0.0
        ultimo_som = momento

        if em_conversa:
            nuvem.aquecer()
            voz.abrir_saida()

        def procurar(parte):
            return self.foi_chamado(transcrever_no_pc(np.concatenate(parte)))

        while True:
            if self.deve_parar(gravando=True):
                return None

            bloco, volume, momento = self._proximo()
            blocos.append(bloco)
            volumes.append(volume)

            # O maior volume desta fala, mesmo depois que a pessoa para
            pico = max(pico, float(np.percentile(volumes[-40:], 85)))

            if volume > self._limite_para_continuar(pico, minimo):
                ultimo_som = momento

            if not chamado and len(volumes) > 16:
                # Alguém bem mais perto começou a falar por cima do fundo:
                # a gravação recomeça com essa pessoa
                antes = float(np.percentile(volumes[:-6], 90))

                if sum(v > 2.2 * antes for v in volumes[-6:]) >= 4:
                    del blocos[:-10], volumes[:-10]
                    busca = None
                    pico = 0.0
                    ultimo_som = momento
                    comecou = momento - len(blocos) * DURACAO_BLOCO
                    proxima_busca = len(blocos) + int(PRIMEIRA_BUSCA / DURACAO_BLOCO)

            # Já sabemos se chamaram?
            if busca and busca.done() and not chamado:
                if busca.result():
                    chamado = True
                    self.ao_mudar("ouvindo")
                    nuvem.aquecer()
                    voz.abrir_saida()
                    # Descarta a conversa de antes do chamado
                    del blocos[:inicio_busca], volumes[:inicio_busca]
                busca = None

            if not chamado and not busca and len(blocos) >= proxima_busca:
                largura = int((OUTRAS_BUSCAS + 1) / DURACAO_BLOCO)
                inicio_busca = max(0, len(blocos) - largura)
                busca = em_paralelo(procurar, blocos[inicio_busca:])
                proxima_busca = len(blocos) + int(OUTRAS_BUSCAS / DURACAO_BLOCO)

            if len(blocos) % 2:
                continue

            # Há quanto tempo a voz parou?
            if momento - ultimo_som < 0.15:
                _, pausa = self._voz_na_janela(blocos[-por_janela:])
            else:
                # Silêncio total: não precisa nem consultar o detector de voz
                pausa = max(pausa + 2 * DURACAO_BLOCO, momento - ultimo_som)

            # Com barulho em volta, não fica preso esperando um silêncio que não vem
            maximo = 15 if self._volume_do_fundo() > minimo else MAXIMO_FALA
            cheio = len(blocos) * DURACAO_BLOCO >= maximo

            if pausa < PAUSA_ANTECIPAR and not cheio:
                if antecipada is not None:
                    antecipada.cancel()
                    antecipada = None        # voltou a falar
                    self.ao_mudar("ouvindo")
                continue

            if antecipada is None:
                pronto = pausa >= fim_da_fala or cheio

                # Quem fala muito faz várias pausas. Antecipar em todas gastaria
                # o limite do Groq à toa, então só tenta uma vez, em falas curtas
                curta = (tentativas == 0
                         and len(blocos) * DURACAO_BLOCO <= FALA_CURTA)

                if chamado and (pronto or antecipar and curta):
                    tentativas += 1
                    parou = momento - pausa
                    percebeu = time.perf_counter()
                    self.ao_mudar("interpretando")
                    antecipada = em_paralelo(transcrever, np.concatenate(blocos))

                elif pronto and not busca:
                    # O nome pode ter vindo no fim: "abre o YouTube, Jarvis"
                    parou = momento - pausa
                    percebeu = time.perf_counter()
                    largura = int(6 / DURACAO_BLOCO)
                    texto = transcrever_no_pc(np.concatenate(blocos[-largura:]))

                    if not self.foi_chamado(texto):
                        return Fala(texto, False, {})

                    if self.comando_fechado(texto):
                        # Entendido aqui mesmo: não precisa da nuvem
                        return Fala(texto, True, {
                            "comecou": comecou, "parou": parou,
                            "percebeu": percebeu, "texto": time.perf_counter()
                        })

                    chamado = True
                    self.ao_mudar("interpretando")
                    antecipada = em_paralelo(transcrever, np.concatenate(blocos))

                continue

            if not antecipada.done():
                continue                     # segue ouvindo enquanto transcreve

            texto = antecipada.result()
            pronto = pausa >= fim_da_fala or cheio

            if parece_incompleta(texto) and pausa < PAUSA_LONGA and not cheio:
                continue

            if pronto or self.comando_fechado(texto):
                agora = time.perf_counter()
                self._volume_da_pessoa = (
                    0.7 * self._volume_da_pessoa + 0.3 * pico
                    if self._volume_da_pessoa else pico
                )

                return Fala(texto, chamado, {
                    "comecou": comecou, "parou": parou,
                    "percebeu": percebeu, "texto": agora
                })

    # Interrupção

    def vigiar(self, ativo):
        """Presta atenção enquanto `ativo()`: o Jarvis está pensando ou falando.

        Devolve None quando acaba, ("parar", texto) ou ("pedido", texto).
        """
        minimo = max(ajustes["escuta"]["limite_volume"], 0.006,
                     0.3 * self._volume_da_pessoa, 1.5 * self._volume_do_fundo())
        ultimos = deque(maxlen=int(0.4 / DURACAO_BLOCO))
        altos = deque(maxlen=5)
        por_nome = self.por_detector()

        if por_nome:
            self._detector.zerar()

        while ativo():
            if self.deve_parar(gravando=True):
                return None

            interromper = ajustes["escuta"]["interromper"]

            if not interromper and not por_nome:
                self.microfone.ler()
                continue

            bloco, volume = self._ler_sem_eco()

            # "Hey, Jarvis" cala na hora, mesmo com outras pessoas conversando
            if por_nome and self._detector.ouvir(bloco) >= CERTEZA:
                return "chamado", "Hey, Jarvis"

            if not interromper:
                continue

            ultimos.append(bloco)
            eco = voz.eco()

            # Quanto da própria voz ainda escapa do cancelador? Só desconfia
            # de um som bem mais alto do que isso
            conhecendo = eco > 0.005 and len(self._razoes) < 30
            limite = max(minimo, self._rigor * self._eco_esperado() * eco)
            alto = volume > limite and not conhecendo
            altos.append(alto)

            if eco > 0.02 and not alto:
                self._razoes.append(volume / eco)

            if sum(altos) >= 4:
                resultado = self._conferir_interrupcao(list(ultimos))

                if resultado:
                    return resultado

                ultimos.clear()
                altos.clear()

        return None

    def _ler_sem_eco(self):
        """Um bloco do microfone já sem a voz do Jarvis: (áudio, volume)."""
        bloco, volume, momento, posicao = self.microfone.ler()
        tocado = voz.tocado()

        if not tocado:
            return bloco, volume

        abertura, tocadas, quando, referencia = tocado
        # Posição do que tocava quando este bloco terminou de ser captado
        # (50 ms antes, para nunca pedir um som que ainda não foi registrado;
        # o eco sempre demora mais do que isso para voltar)
        prevista = int(tocadas + (momento - quando - 0.05) * 16000)

        if (self._encaixe is None or self._encaixe[0] != abertura
                or abs(posicao + self._encaixe[1] - prevista) > 1600):
            # Começo, som reaberto ou falha: alinha e aprende de novo
            self._encaixe = (abertura, prevista - posicao)
            self._eco.zerar()
            self._razoes.clear()
            self._lido_ate = None

        fim = posicao + self._encaixe[1]

        if self._lido_ate != fim - len(bloco):
            passado = Cancelador.PARTES * Cancelador.N
            self._eco.relembrar(
                referencia.trecho(fim - len(bloco) - passado, passado)
            )

        self._lido_ate = fim
        limpo = self._eco.limpar(
            bloco, referencia.trecho(fim - len(bloco), len(bloco))
        )

        return limpo, float(np.sqrt(np.mean(limpo ** 2)))

    def _eco_esperado(self):
        if len(self._razoes) < 30:
            return 0.5

        return float(np.percentile(self._razoes, 97))

    def _conferir_interrupcao(self, blocos):
        """Alguém falou por cima: pausa, ouve até o fim e decide."""
        falando = voz.falando()
        voz.pausar()
        por_janela = int(JANELA_VOZ / DURACAO_BLOCO)
        volumes = [float(np.sqrt(np.mean(b ** 2))) for b in blocos]
        limpos = baixos = 0

        while limpos < int(4 / DURACAO_BLOCO):
            if self.deve_parar(gravando=True):
                return None

            bloco, volume = self._ler_sem_eco()
            blocos.append(bloco)
            volumes.append(volume)
            limpos += 1
            baixos = baixos + 1 if volume < 0.3 * max(volumes) else 0

            if limpos % 2 or limpos * DURACAO_BLOCO < 0.5:
                continue

            _, parou_ha = self._voz_na_janela(blocos[-por_janela:])

            if parou_ha >= 0.3 or baixos * DURACAO_BLOCO >= 0.35:
                break

        audio = np.concatenate(blocos)
        texto = ""

        if trechos_com_voz(audio):
            texto = transcrever_no_pc(audio, dica=DICA_INTERROMPER)

        resultado = self._classificar(texto, falando)

        if resultado and resultado[0] == "pedido":
            # É um pedido novo: usa a melhor transcrição
            resultado = "pedido", transcrever(audio)

        if resultado is None:
            # Não era com ele (tosse, outra conversa, eco): segue de onde parou
            self._rigor = min(self._rigor * 1.15, 5.0)
            voz.continuar()

        return resultado

    def _classificar(self, texto, falando):
        if not texto:
            return None

        chamou = self.foi_chamado(texto)
        # Tira o começo que pode ser o próprio Jarvis falando
        proprias = set(normalizar(falando).split())
        partes = [texto] + [p for p in texto.replace("!", ".").replace(",", ".")
                            .split(".") if p.strip()]

        for parte in partes:
            palavras = [p for p in normalizar(parte).split()
                        if not self.foi_chamado(p)]

            if palavras and eh_interrupcao(" ".join(palavras)) and (
                chamou or not set(palavras) <= proprias
            ):
                return "parar", texto

        if chamou and "jarvis" not in proprias:
            # Só o nome, ou o nome e uma palavra mal ouvida: ele para e escuta
            resto = [p for p in normalizar(texto).split() if not self.foi_chamado(p)]

            return ("pedido" if len(resto) >= 2 else "parar"), texto

        return None
