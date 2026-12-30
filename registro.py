"""Guarda os erros em jarvis_erros.txt (nunca o que você fala)."""

import traceback

from datetime import datetime
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent / "jarvis_erros.txt"
TAMANHO_MAXIMO = 200_000


def registrar_erro(erro):
    try:
        if ARQUIVO.exists() and ARQUIVO.stat().st_size > TAMANHO_MAXIMO:
            ARQUIVO.unlink()

        with open(ARQUIVO, "a", encoding="utf-8") as arquivo:
            arquivo.write(f"\n[{datetime.now():%d/%m/%Y %H:%M:%S}]\n")
            arquivo.write("".join(traceback.format_exception(erro)))

    except OSError:
        pass
