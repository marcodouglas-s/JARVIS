"""Liga o Jarvis sem terminal. É este arquivo que o ícone abre.

Com --segundo-plano, liga sem abrir a janela do painel.
"""

import ctypes
import os
import sys
import time

from pathlib import Path

PASTA = Path(__file__).resolve().parent
os.chdir(PASTA)
sys.path.insert(0, str(PASTA))

# Sem terminal não há onde escrever as mensagens
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")

if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import painel
from registro import ARQUIVO, registrar_erro


def ligar():
    segundo_plano = "--segundo-plano" in sys.argv

    # O painel abre primeiro, para mostrar "Iniciando" enquanto carrega
    if painel.iniciar(janela=not segundo_plano) == painel.JA_ABERTO:
        if not segundo_plano:
            painel.mostrar_janela()
        return

    try:
        import main
        main.iniciar()

    except Exception as erro:
        registrar_erro(erro)

        if isinstance(erro, ImportError):
            erro = f"Falta um componente ({erro.name}). Rode o instalar.bat."

        ctypes.windll.user32.MessageBoxW(
            0,
            f"O Jarvis não conseguiu ligar.\n\n{erro}\n\n"
            f"Os detalhes estão em:\n{ARQUIVO}",
            "Jarvis", 0x10
        )

    finally:
        painel.publicar(estado="desligado", voce="", jarvis="", timers=[])
        time.sleep(0.5)


if __name__ == "__main__":
    ligar()
