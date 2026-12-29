"""Memória do Jarvis: fatos guardados no arquivo memoria.json."""

import difflib
import json

from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent / "memoria.json"
MAXIMO = 100


def listar():
    try:
        return json.loads(ARQUIVO.read_text(encoding="utf-8"))

    except FileNotFoundError:
        return []

    except json.JSONDecodeError:
        # Guarda o arquivo com defeito em vez de perder tudo
        ARQUIVO.replace(ARQUIVO.with_suffix(".defeito.json"))
        return []


def _salvar(fatos):
    ARQUIVO.write_text(
        json.dumps(fatos, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def guardar(fato):
    fato = fato.strip(" .!?")
    fatos = listar()

    if fato and fato not in fatos:
        _salvar((fatos + [fato])[-MAXIMO:])


def apagar(fato):
    """Apaga o fato mais parecido e o devolve, ou None."""
    fatos = listar()
    opcoes = {f.lower(): f for f in fatos}
    parecido = difflib.get_close_matches(
        fato.lower().strip(" .!?"), opcoes, n=1, cutoff=0.7
    )

    if not parecido:
        return None

    apagado = opcoes[parecido[0]]
    fatos.remove(apagado)
    _salvar(fatos)

    return apagado


def apagar_tudo():
    _salvar([])
