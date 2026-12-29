import io
import queue
import re
import threading
import wave
import winsound

import numpy as np

from pathlib import Path
from piper_tts import PiperVoice
from scipy.io import wavfile
from scipy.signal import butter, sosfilt


# CONFIGURAÇÕES DA VOZ
MODELO_VOZ = "pt_BR-faber-medium"   # ou "pt_BR-cadu-medium"

VELOCIDADE = 0.92
GRAVES = 0.30
EFEITO_DIGITAL = 0.06
REVERBERACAO = 0.07

PASTA = Path(__file__).resolve().parent

print("Carregando voz do Jarvis...")

voz_jarvis = PiperVoice.load(str(PASTA / f"{MODELO_VOZ}.onnx"))

print("Voz carregada!")


def limpar_texto(texto):
    texto = re.sub(r"[*#_`]", "", texto)
    texto = texto.replace("JARVIS", "Jarvis")
    texto = texto.replace("Avinor", "Avinór")

    return texto.strip()


def aplicar_efeitos(taxa, audio):
    """Recebe o áudio original e devolve um WAV pronto, em bytes."""

    audio = audio.astype(np.float64)

    if audio.ndim > 1:
        audio = audio.mean(axis=1)

    # Reforço das frequências graves
    filtro = butter(2, 220, btype="lowpass", fs=taxa, output="sos")
    audio = audio + sosfilt(filtro, audio) * GRAVES

    # Efeito eletrônico sutil
    tempo = np.arange(len(audio)) / taxa
    audio *= 1 + EFEITO_DIGITAL * np.sin(2 * np.pi * 35 * tempo)

    # Reverberação leve
    atraso = int(taxa * 0.045)

    if len(audio) > atraso:
        audio[atraso:] += audio[:-atraso].copy() * REVERBERACAO

    # Normalização do volume
    pico = np.max(np.abs(audio), initial=0)

    if pico > 0:
        audio = audio / pico * 30000

    # Reduz velocidade e deixa a voz mais grave
    saida = io.BytesIO()
    wavfile.write(saida, int(taxa * VELOCIDADE), audio.astype(np.int16))

    return saida.getvalue()


def gerar_audio(texto):
    texto = limpar_texto(texto)

    if not re.search(r"\w", texto):
        return None

    original = io.BytesIO()

    with wave.open(original, "wb") as wav:
        voz_jarvis.synthesize_wav(texto, wav)

    original.seek(0)

    return aplicar_efeitos(*wavfile.read(original))


# Uma thread prepara o áudio e outra toca. Assim a próxima frase
# fica pronta enquanto a atual ainda está sendo falada.
_textos = queue.Queue()
_audios = queue.Queue()


def _preparar():
    while True:
        texto = _textos.get()

        try:
            audio = gerar_audio(texto)

            if audio:
                _audios.put(audio)

        except Exception as erro:
            print(f"Erro ao gerar voz: {erro}")

        finally:
            _textos.task_done()


def _tocar():
    while True:
        audio = _audios.get()

        try:
            winsound.PlaySound(audio, winsound.SND_MEMORY)

        except Exception as erro:
            print(f"Erro na reprodução de voz: {erro}")

        finally:
            _audios.task_done()


threading.Thread(target=_preparar, daemon=True).start()
threading.Thread(target=_tocar, daemon=True).start()


def enfileirar(texto):
    """Fala sem travar o programa."""
    _textos.put(texto)


def esperar():
    """Espera terminar tudo o que está na fila."""
    _textos.join()
    _audios.join()


def falar(texto):
    """Fala e espera terminar."""
    enfileirar(texto)
    esperar()


if __name__ == "__main__":
    falar(
        "Bom dia, senhor Marco. "
        "Jarvis à sua disposição. "
        "Estou pronto para começar. "
        "O que faremos hoje, senhor?"
    )
