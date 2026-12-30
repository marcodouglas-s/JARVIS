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

from audio import DURACAO_BLOCO, Microfone, SemMicrofone, procurar_de_novo
from config import MODELO_OUVIDO, ajustes
from eco import Cancelador
from texto import eh_interrupcao, normalizar, parece_incompleta

JANELA_VOZ = 1.2              # trecho analisado para saber se há voz, em segundos
PAUSA_ANTECIPAR = 0.3         # pausa em que a transcrição começa
PAUSA_LONGA = 1.2             # tolerância quando a frase parece incompleta
MAXIMO_FALA = 30
PRIMEIRA_BUSCA = 0.75         # procura o "Jarvis" depois deste tempo de fala
OUTRAS_BUSCAS = 2.5           # e de tanto em tanto, se a fala continuar

# O Whisper acerta mais quando recebe exemplos do que costuma ser dito. Sem
# isso, "chega" e "espere" saem errados na maioria das vezes.
DICA_CHAMADO = "Jarvis, abre o YouTube. Jarvis, que horas são?"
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


def transcrever(audio):
    """A melhor transcrição disponível: Groq, se autorizado; senão, o PC."""
    if nuvem.disponivel():
        arquivo = io.BytesIO()
        wavfile.write(
            arquivo, 16000, (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        )

        try:
            texto = nuvem.transcrever(arquivo.getvalue())

            if texto:
                return texto

        except nuvem.SemNuvem as erro:
            print(f"[usando a transcrição do PC: {erro}]")

    return transcrever_no_pc(audio, beam_size=3)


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

                if em_conversa and time.perf_counter() - inicio > espera:
                    # Não vai embora se a pessoa acabou de começar
                    if max(list(volumes)[-6:]) <= minimo:
                        return None

                if self._blocos % 2 or max(list(volumes)[-4:]) <= minimo:
                    continue

                falado, parou_ha = self._voz_na_janela(janela)

                if falado >= 0.15 and parou_ha < 0.25:
                    break

                if em_conversa and time.perf_counter() - inicio > espera:
                    return None

            # 2. Gravar até a pessoa terminar
            fala = self._gravar(list(janela), momento, em_conversa, minimo,
                                fim_da_fala, antecipar)

            if fala is None or fala.chamou or em_conversa:
                return fala

            # Falaram, mas não com o Jarvis: continua esperando
            if fala.texto:
                print(f"[ignorado: {fala.texto}]")

            janela.clear()
            volumes.clear()

    def _gravar(self, blocos, momento, em_conversa, minimo, fim_da_fala, antecipar):
        por_janela = int(JANELA_VOZ / DURACAO_BLOCO)
        comecou = momento - len(blocos) * DURACAO_BLOCO
        chamado = em_conversa
        busca = None                # procura do "Jarvis" em andamento
        inicio_busca = 0
        proxima_busca = len(blocos) + int(PRIMEIRA_BUSCA / DURACAO_BLOCO)
        antecipada = None           # transcrição em andamento
        parou = momento
        percebeu = momento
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

            if volume > minimo:
                ultimo_som = momento

            # Já sabemos se chamaram?
            if busca and busca.done() and not chamado:
                if busca.result():
                    chamado = True
                    self.ao_mudar("ouvindo")
                    nuvem.aquecer()
                    voz.abrir_saida()
                    # Descarta a conversa de antes do chamado
                    del blocos[:inicio_busca]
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

            cheio = len(blocos) * DURACAO_BLOCO >= MAXIMO_FALA

            if pausa < PAUSA_ANTECIPAR and not cheio:
                antecipada = None            # voltou a falar
                continue

            if antecipada is None:
                pronto = pausa >= fim_da_fala or cheio

                if chamado and (antecipar or pronto):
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

                return Fala(texto, chamado, {
                    "comecou": comecou, "parou": parou,
                    "percebeu": percebeu, "texto": agora
                })

    # Interrupção

    def vigiar(self, ativo):
        """Presta atenção enquanto `ativo()`: o Jarvis está pensando ou falando.

        Devolve None quando acaba, ("parar", texto) ou ("pedido", texto).
        """
        minimo = max(ajustes["escuta"]["limite_volume"], 0.006)
        ultimos = deque(maxlen=int(0.4 / DURACAO_BLOCO))
        altos = deque(maxlen=5)

        while ativo():
            if self.deve_parar(gravando=True):
                return None

            if not ajustes["escuta"]["interromper"]:
                self.microfone.ler()
                continue

            bloco, volume = self._ler_sem_eco()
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
        limpos = 0

        while limpos < int(4 / DURACAO_BLOCO):
            if self.deve_parar(gravando=True):
                return None

            blocos.append(self._ler_sem_eco()[0])
            limpos += 1

            if limpos % 2 or limpos * DURACAO_BLOCO < 0.5:
                continue

            _, parou_ha = self._voz_na_janela(blocos[-por_janela:])

            if parou_ha >= 0.3:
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
