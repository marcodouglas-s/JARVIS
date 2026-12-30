"""Configurações do Jarvis.

Os valores daqui são o ponto de partida. O que você muda no painel fica em
ajustes.json, que não vai para o GitHub.
"""

import copy
import json
import os
import threading

from pathlib import Path

VERSAO = "7.0"

PASTA = Path(__file__).resolve().parent
ARQUIVO_AJUSTES = PASTA / "ajustes.json"

NOME_IA = "Jarvis"
NOME_USUARIO = "Marco"

# IA do próprio PC
MODELO = "llama3.2:3b"
URL_OLLAMA = "http://127.0.0.1:11434/api/chat"

# Reconhecimento de voz do próprio PC
MODELO_OUVIDO = "base"

PERFIS_DE_VOZ = {
    "classico": {
        "nome": "Clássico",
        "tom": -2.0, "corpo": 0.3, "velocidade": 0.97, "graves": 2.5,
        "presenca": 1.5, "volume": 1.0, "reverberacao": 4, "efeitos": 10,
        "intervalo": 0.16,
    },
    "cinematografico": {
        "nome": "Cinematográfico",
        "tom": -3.0, "corpo": 0.4, "velocidade": 0.97, "graves": 4.5,
        "presenca": 2.5, "volume": 1.0, "reverberacao": 12, "efeitos": 45,
        "intervalo": 0.20,
    },
    "executivo": {
        "nome": "Executivo",
        "tom": -1.5, "corpo": 0.3, "velocidade": 1.12, "graves": 1.0,
        "presenca": 3.0, "volume": 1.0, "reverberacao": 0, "efeitos": 0,
        "intervalo": 0.08,
    },
    "faber": {
        "nome": "Faber original",
        "natural": True,
        "tom": 0, "corpo": 0, "velocidade": 1.0, "graves": 0,
        "presenca": 0, "volume": 1.0, "reverberacao": 0, "efeitos": 0,
        "intervalo": 0.12,
    },
}

# Limites aceitos para cada ajuste numérico: (mínimo, máximo)
LIMITES_VOZ = {
    "tom": (-6, 3), "corpo": (0, 1), "velocidade": (0.75, 1.4),
    "graves": (-3, 9), "presenca": (-3, 6), "volume": (0.2, 1.5),
    "reverberacao": (0, 40), "efeitos": (0, 100), "intervalo": (0, 0.8),
}

PADRAO = {
    # "nuvem": usa o Groq, se houver chave. "local": nada sai deste PC
    "modo": "nuvem",

    "personalidade": {
        "elegancia": 100,
        "inteligencia": 100,
        "formalidade": 90,
        "objetividade": 90,
        "sarcasmo": 65,
        "humor": 55,
        "proatividade": 60,
    },

    "voz": {
        "modelo": "pt_BR-faber-medium",
        "perfil": "cinematografico",
        "mudancas": {},          # ajustes finos feitos em cada perfil
    },

    "escuta": {
        "microfone": None,       # None = o microfone padrão do Windows
        # "ei jarvis": detector próprio, imediato e que ignora outras conversas.
        # "jarvis": aceita só o nome, mas transcreve tudo e é mais lento
        "ativacao": "ei jarvis",
        "limite_volume": 0.004,  # som abaixo disso é tratado como silêncio
        "fim_da_fala": 0.5,      # pausa que encerra a fala, em segundos
        "antecipar": True,       # transcreve já na pausa, antes de confirmar
        "janela_conversa": 6,    # segundos para continuar sem dizer "Jarvis"
        "interromper": True,     # escuta "pare" enquanto ele fala
        "threads": 0,            # processamento do ouvido; 0 = automático
    },

    # O que tiver estas expressões é assunto de trabalho: a IA do PC responde
    # e nada vai para a nuvem
    "palavras_trabalho": [
        "avinor", "minha empresa", "nossa empresa", "meu trabalho",
        "meu chefe", "meu cliente", "nosso cliente", "nosso fornecedor",
        "folha de pagamento", "nota fiscal", "corporativo"
    ],
}

_trava = threading.RLock()


def _misturar(padrao, salvo):
    """Completa o que foi salvo com o padrão. Ignora tipos errados."""
    resultado = copy.deepcopy(padrao)

    if not isinstance(salvo, dict):
        return resultado

    for chave, valor in salvo.items():
        if chave not in padrao:
            continue

        esperado = padrao[chave]

        if isinstance(esperado, dict):
            resultado[chave] = (
                valor if not esperado and isinstance(valor, dict)
                else _misturar(esperado, valor)
            )
        elif esperado is None or isinstance(valor, type(esperado)) or (
            isinstance(esperado, float) and isinstance(valor, (int, float))
        ):
            resultado[chave] = valor

    return resultado


def _ler():
    try:
        return _misturar(
            PADRAO, json.loads(ARQUIVO_AJUSTES.read_text(encoding="utf-8"))
        )
    except (OSError, ValueError):
        return copy.deepcopy(PADRAO)


ajustes = _ler()


def gravar_json(caminho, dados):
    """Grava por inteiro ou não grava: uma queda de luz não corrompe."""
    provisorio = caminho.with_suffix(caminho.suffix + ".novo")
    provisorio.write_text(
        json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(provisorio, caminho)


def salvar():
    with _trava:
        gravar_json(ARQUIVO_AJUSTES, ajustes)


def _entre(valor, limites):
    return max(limites[0], min(limites[1], float(valor)))


def mudar_personalidade(nome, valor):
    with _trava:
        if nome not in PADRAO["personalidade"]:
            raise ValueError(f"não existe o traço {nome}")

        ajustes["personalidade"][nome] = round(_entre(valor, (0, 100)))
        salvar()


def mudar_modo(modo):
    with _trava:
        if modo not in ("nuvem", "local"):
            raise ValueError(f"não existe o modo {modo}")

        ajustes["modo"] = modo
        salvar()


def mudar_perfil(perfil):
    with _trava:
        if perfil not in PERFIS_DE_VOZ:
            raise ValueError(f"não existe o perfil {perfil}")

        ajustes["voz"]["perfil"] = perfil
        salvar()


def mudar_voz(nome, valor):
    """Ajuste fino do perfil em uso."""
    with _trava:
        if nome not in LIMITES_VOZ:
            raise ValueError(f"não existe o ajuste {nome}")

        perfil = ajustes["voz"]["perfil"]
        ajustes["voz"]["mudancas"].setdefault(perfil, {})[nome] = round(
            _entre(valor, LIMITES_VOZ[nome]), 3
        )
        salvar()


def restaurar_voz():
    with _trava:
        ajustes["voz"]["mudancas"].pop(ajustes["voz"]["perfil"], None)
        salvar()


def perfil_de_voz():
    """Perfil em uso, já com os ajustes finos."""
    with _trava:
        nome = ajustes["voz"]["perfil"]

        if nome not in PERFIS_DE_VOZ:
            nome = PADRAO["voz"]["perfil"]

        perfil = dict(PERFIS_DE_VOZ[nome])
        mudancas = ajustes["voz"]["mudancas"].get(nome, {})

        for chave, valor in mudancas.items():
            if chave in LIMITES_VOZ and isinstance(valor, (int, float)):
                perfil[chave] = _entre(valor, LIMITES_VOZ[chave])

        # O perfil original não passa por efeitos, a não ser que você mexa
        if set(mudancas) - {"volume", "velocidade", "intervalo"}:
            perfil.pop("natural", None)

        return perfil
