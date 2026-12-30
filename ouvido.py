import io

from collections import deque
from math import gcd

import numpy as np
import sounddevice as sd

from faster_whisper import WhisperModel
from scipy.io import wavfile
from scipy.signal import resample_poly

import nuvem


# CONFIGURAÇÕES
MICROFONE = None
MODELO = "base"          # "small" entende melhor, mas é mais lento
BEAM_SIZE = 3            # 1 = mais rápido, 3 = costuma errar menos

LIMITE_SILENCIO = 0.008  # volume acima disso conta como som
TEMPO_INICIO = 0.2       # som contínuo necessário para começar (ignora cliques)
TEMPO_SILENCIO = 0.8     # pausa que encerra a fala
TEMPO_ANTES = 0.5        # áudio guardado de antes da fala começar
TEMPO_MAXIMO = 30        # duração máxima da fala
TEMPO_ESPERA = 8         # quanto esperar até alguém falar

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


def _ao_medir(volume):
    pass


def configurar_ao_medir(funcao):
    """Define quem recebe o volume do microfone, 10 vezes por segundo."""
    global _ao_medir
    _ao_medir = funcao


def gravar(espera_maxima):
    """Grava uma fala. Retorna (audio, taxa), ou (None, taxa) se ninguém falou."""

    dispositivo = sd.query_devices(MICROFONE, "input")
    taxa = int(dispositivo["default_samplerate"])
    bloco = taxa // BLOCOS_POR_SEGUNDO

    blocos_inicio = em_blocos(TEMPO_INICIO)

    # Guarda só os últimos instantes enquanto ninguém fala
    antes = deque(maxlen=em_blocos(TEMPO_ANTES) + blocos_inicio)

    gravacao = []
    falando = False
    com_som = 0
    silencio = 0
    espera = 0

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

                elif espera >= em_blocos(espera_maxima):
                    return None, taxa

                continue

            gravacao.append(audio)
            silencio = 0 if tem_som else silencio + 1

            if silencio >= em_blocos(TEMPO_SILENCIO):
                break

            if len(gravacao) >= em_blocos(TEMPO_MAXIMO):
                break

    return np.concatenate(gravacao), taxa


_ultima_fala = None


def melhorar(texto):
    """Refaz a última transcrição no Groq, que entende melhor.

    Só é chamado depois que o Jarvis foi chamado. Se o Groq falhar,
    devolve o texto que o PC já tinha entendido.
    """
    if _ultima_fala is None:
        return texto

    arquivo = io.BytesIO()
    audio = np.clip(_ultima_fala, -1, 1)
    wavfile.write(arquivo, 16000, (audio * 32767).astype(np.int16))

    try:
        return nuvem.transcrever(arquivo.getvalue()) or texto

    except Exception as erro:
        print(f"[usando a transcrição do PC: {erro}]")
        return texto


def ouvir(espera=TEMPO_ESPERA, silencioso=False):
    """Ouve uma fala e devolve o texto. silencioso=True: modo de espera."""

    global _ultima_fala
    _ultima_fala = None

    if not silencioso:
        print("\n🎙️ Ouvindo... Pode falar, senhor.")

    audio, taxa = gravar(espera)

    if audio is None:
        if not silencioso:
            print("Nenhuma fala detectada.")
        return ""

    if DIAGNOSTICO:
        print(
            f"[gravação: {len(audio) / taxa:.1f}s | "
            f"pico: {np.max(np.abs(audio)):.3f}]"
        )

    if not silencioso:
        print("🧠 Interpretando sua fala...")

    divisor = gcd(taxa, 16000)

    audio = resample_poly(
        audio,
        16000 // divisor,
        taxa // divisor
    ).astype(np.float32)

    _ultima_fala = audio

    segmentos, _ = modelo.transcribe(
        audio,
        language="pt",
        beam_size=BEAM_SIZE,
        vad_filter=True,
        initial_prompt="Conversa com o assistente Jarvis.",
        condition_on_previous_text=False
    )

    return " ".join(
        segmento.text.strip()
        for segmento in segmentos
    ).strip()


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
