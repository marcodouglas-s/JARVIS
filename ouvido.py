import io
import time

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from math import gcd

import numpy as np
import sounddevice as sd

from faster_whisper import WhisperModel
from faster_whisper.vad import get_speech_timestamps
from scipy.io import wavfile
from scipy.signal import resample_poly

import nuvem


# CONFIGURAÇÕES
MICROFONE = None
MODELO = "base"          # usado para notar o "Jarvis" e quando falta internet

LIMITE_SILENCIO = 0.008  # volume acima disso conta como som
TEMPO_INICIO = 0.2       # som contínuo necessário para começar (ignora cliques)
TEMPO_SILENCIO = 0.6     # pausa que encerra a fala (suba se ele te cortar)
TEMPO_ANTES = 0.5        # áudio guardado de antes da fala começar
TEMPO_MAXIMO = 30        # duração máxima da fala
TEMPO_ESPERA = 8         # quanto esperar até alguém falar
TEMPO_CHAMADO = 1.0      # procura o "Jarvis" depois deste tempo de fala

DIAGNOSTICO = True       # mostra duração e volume de cada gravação

BLOCOS_POR_SEGUNDO = 10


def em_blocos(segundos):
    return max(1, round(segundos * BLOCOS_POR_SEGUNDO))


print("Carregando reconhecimento de voz...")

modelo = WhisperModel(
    MODELO,
    device="cpu",
    compute_type="int8"
)

print("Reconhecimento de voz carregado!")

_segundo_plano = ThreadPoolExecutor(max_workers=1)

parou_de_falar = 0.0     # momento em que a última fala terminou


# Quem acompanha a escuta (o painel)
def _ao_medir(volume):
    pass


def _ao_mudar(estado):
    pass


def configurar(ao_medir, ao_mudar):
    """ao_medir recebe o volume; ao_mudar recebe "ouvindo" ou "pensando"."""
    global _ao_medir, _ao_mudar
    _ao_medir = ao_medir
    _ao_mudar = ao_mudar


def para_16k(audio, taxa):
    divisor = gcd(taxa, 16000)

    return resample_poly(
        audio, 16000 // divisor, taxa // divisor
    ).astype(np.float32)


def transcrever_no_pc(audio, beam_size=1):
    segmentos, _ = modelo.transcribe(
        audio,
        language="pt",
        beam_size=beam_size,
        temperature=0,
        vad_filter=True,
        without_timestamps=True,
        initial_prompt="Conversa com o assistente Jarvis.",
        condition_on_previous_text=False
    )

    return " ".join(segmento.text.strip() for segmento in segmentos).strip()


def transcrever(audio, reserva=None):
    """Usa o Groq. Se ele falhar, usa a reserva ou transcreve no PC."""
    arquivo = io.BytesIO()
    wavfile.write(
        arquivo, 16000, (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    )

    try:
        texto = nuvem.transcrever(arquivo.getvalue())

        if texto:
            return texto

    except Exception as erro:
        print(f"[usando a transcrição do PC: {erro}]")

    return reserva or transcrever_no_pc(audio, beam_size=3)


def gravar(espera_maxima, ao_comecar=None, conferir=None):
    """Grava uma fala.

    ao_comecar: chamado quando alguém começa a falar.
    conferir: roda em segundo plano com o começo da fala, enquanto a
    pessoa ainda está falando.

    Retorna (áudio em 16 kHz ou None, conferência em andamento ou None).
    """
    global parou_de_falar

    dispositivo = sd.query_devices(MICROFONE, "input")
    taxa = int(dispositivo["default_samplerate"])
    bloco = taxa // BLOCOS_POR_SEGUNDO

    blocos_inicio = em_blocos(TEMPO_INICIO)

    # Guarda só os últimos instantes enquanto ninguém fala
    antes = deque(maxlen=em_blocos(TEMPO_ANTES) + blocos_inicio)

    gravacao = []
    conferencia = None
    falando = False
    com_som = 0
    silencio = 0
    espera = 0
    falados = 0

    with sd.InputStream(
        device=MICROFONE,
        samplerate=taxa,
        channels=1,
        dtype="float32",
        blocksize=bloco
    ) as stream:

        while True:

            dados, _ = stream.read(bloco)
            audio = dados[:, 0].copy()
            volume = float(np.sqrt(np.mean(audio ** 2)))
            tem_som = volume > LIMITE_SILENCIO
            _ao_medir(volume)

            if not falando:

                antes.append(audio)
                espera += 1
                com_som = com_som + 1 if tem_som else 0

                if com_som >= blocos_inicio:
                    falando = True
                    gravacao = list(antes)

                    if ao_comecar:
                        ao_comecar()

                elif espera >= em_blocos(espera_maxima):
                    return None, None

                continue

            gravacao.append(audio)
            falados += 1
            silencio = 0 if tem_som else silencio + 1

            terminou = (silencio >= em_blocos(TEMPO_SILENCIO)
                        or len(gravacao) >= em_blocos(TEMPO_MAXIMO))

            if conferir and not conferencia and (
                terminou or falados >= em_blocos(TEMPO_CHAMADO)
            ):
                comeco = np.concatenate(gravacao)
                conferencia = _segundo_plano.submit(
                    lambda: conferir(para_16k(comeco, taxa))
                )

            if terminou:
                break

    parou_de_falar = time.perf_counter() - silencio / BLOCOS_POR_SEGUNDO
    completo = np.concatenate(gravacao)

    if DIAGNOSTICO:
        print(
            f"[gravação: {len(completo) / taxa:.1f}s | "
            f"pico: {np.max(np.abs(completo)):.3f}]"
        )

    return para_16k(completo, taxa), conferencia


def ouvir(espera=TEMPO_ESPERA):
    """No meio da conversa: tudo o que for dito é para o Jarvis."""

    print("\n🎙️ Ouvindo... Pode falar, senhor.")

    audio, _ = gravar(espera, ao_comecar=nuvem.aquecer)

    if audio is None:
        return ""

    _ao_mudar("pensando")

    # Barulho sem voz não vai para o Groq
    if not get_speech_timestamps(audio):
        return ""

    return transcrever(audio)


def aguardar_chamado(espera, foi_chamado):
    """Espera alguém dizer "Jarvis". Retorna (texto, chamou?).

    O "Jarvis" é procurado só no PC. O áudio vai para o Groq apenas
    depois que ele é encontrado.
    """

    def conferir(comeco):
        achou = foi_chamado(transcrever_no_pc(comeco))

        if achou:
            nuvem.aquecer()
            _ao_mudar("ouvindo")

        return achou

    audio, conferencia = gravar(espera, conferir=conferir)

    if audio is None:
        return "", False

    # Caso comum: "Jarvis, ..." já foi notado enquanto a pessoa falava
    if conferencia.result():
        _ao_mudar("pensando")
        return transcrever(audio), True

    # Pode ter vindo no fim: "abre o YouTube, Jarvis"
    texto = transcrever_no_pc(audio)

    if foi_chamado(texto):
        _ao_mudar("pensando")
        return transcrever(audio, reserva=texto), True

    return texto, False


def preparar():
    """Primeira transcrição, que é mais lenta, antes de precisar dela."""
    _segundo_plano.submit(
        lambda: list(modelo.transcribe(
            np.zeros(16000, dtype=np.float32), language="pt", beam_size=1,
            temperature=0
        )[0])
    )


if __name__ == "__main__":

    print("\n================================")
    print("   JARVIS - TESTE DE MICROFONE")
    print("================================")

    input("\nPressione ENTER para começar...")

    resultado = ouvir()

    if resultado:
        print(f"\nVocê disse: {resultado}")
    else:
        print("\nNão consegui entender.")
