"""Prepara o Jarvis no Windows: baixa o que falta e cria os ícones.

Normalmente é chamado pelo instalar.bat.

    python instalar.py            instala
    python instalar.py --remover  apaga os ícones
"""

import os
import shutil
import subprocess
import sys

from pathlib import Path

PASTA = Path(__file__).resolve().parent
PYTHON = Path(sys.executable).with_name("pythonw.exe")

CRIAR = """
$ErrorActionPreference = 'Stop'
$pasta = [Environment]::GetFolderPath($env:JARVIS_LOCAL)
$atalho = (New-Object -ComObject WScript.Shell).CreateShortcut("$pasta\\Jarvis.lnk")
$atalho.TargetPath = $env:JARVIS_PYTHON
$atalho.Arguments = $env:JARVIS_ARGUMENTOS
$atalho.WorkingDirectory = $env:JARVIS_PASTA
$atalho.IconLocation = "$env:JARVIS_PASTA\\jarvis.ico"
$atalho.WindowStyle = 1
if ($env:JARVIS_TECLA) { $atalho.Hotkey = $env:JARVIS_TECLA }
$atalho.Save()
"""

REMOVER = """
$pasta = [Environment]::GetFolderPath($env:JARVIS_LOCAL)
Remove-Item "$pasta\\Jarvis.lnk" -ErrorAction SilentlyContinue
"""


def rodar(script, local, argumentos="", tecla=""):
    resultado = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        env={
            **os.environ,
            "JARVIS_LOCAL": local,
            "JARVIS_PYTHON": str(PYTHON),
            "JARVIS_PASTA": str(PASTA),
            "JARVIS_ARGUMENTOS": argumentos,
            "JARVIS_TECLA": tecla,
        },
        capture_output=True, text=True, errors="replace"
    )

    if resultado.returncode:
        print(f"Não consegui mexer em {local}:\n{resultado.stderr.strip()}")

    return resultado.returncode == 0


def baixar():
    """Voz, reconhecimento de fala e IA local. Só o que ainda não existe."""
    from config import MODELO, MODELO_OUVIDO, ajustes

    voz = ajustes["voz"]["modelo"]

    if not (PASTA / f"{voz}.onnx").exists():
        print(f"Baixando a voz {voz}...")
        subprocess.run([sys.executable, "-m", "piper_tts.download_voices", voz],
                       cwd=PASTA)

    print("Conferindo o reconhecimento de voz...")
    from faster_whisper import WhisperModel

    try:
        WhisperModel(MODELO_OUVIDO, device="cpu", compute_type="int8",
                     local_files_only=True)
    except Exception:
        print("Baixando (cerca de 150 MB)...")
        WhisperModel(MODELO_OUVIDO, device="cpu", compute_type="int8")

    if not shutil.which("ollama"):
        print("\nO Ollama não está instalado. Sem ele, o modo \"Só neste PC\" não "
              "responde perguntas.\nPara instalar: winget install --id Ollama.Ollama -e")
        return

    modelos = subprocess.run(["ollama", "list"], capture_output=True, text=True,
                             errors="replace").stdout

    if MODELO not in modelos:
        print(f"Baixando a IA local {MODELO} (cerca de 2 GB)...")
        subprocess.run(["ollama", "pull", MODELO])


def instalar():
    baixar()
    print()

    if not PYTHON.exists():
        print(f"Não encontrei {PYTHON}.")
        return

    programa = f'"{PASTA / "jarvis.pyw"}"'

    if rodar(CRIAR, "Desktop", programa, "CTRL+ALT+J"):
        print("Ícone criado na Área de Trabalho (atalho: Ctrl+Alt+J).")

    if rodar(CRIAR, "Programs", programa):
        print("Ícone criado no Menu Iniciar.")

    resposta = input("\nLigar o Jarvis junto com o Windows? (s/n) ")

    if resposta.strip().lower().startswith("s"):
        if rodar(CRIAR, "Startup", programa + " --segundo-plano"):
            print("Pronto: ele vai ligar sozinho, em segundo plano.")

    elif rodar(REMOVER, "Startup"):
        print("Certo: ele só liga quando você clicar no ícone.")

    print("\nPode fechar esta janela e abrir o Jarvis pelo ícone.")


def remover():
    for local in ("Desktop", "Programs", "Startup"):
        rodar(REMOVER, local)

    print("Ícones removidos. A pasta do Jarvis continua no lugar.")


if __name__ == "__main__":
    remover() if "--remover" in sys.argv else instalar()
