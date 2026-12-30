import json
import re
import time
import urllib.error
import urllib.request

from datetime import datetime

import memoria
import nuvem

from automacao import executar
from config import (
    MODELO, PERSONALIDADE, REGRAS_ACOES, REGRAS_SEM_ACOES, URL_OLLAMA
)

MAX_HISTORICO = 12    # mensagens lembradas na conversa (6 trocas)

# Fim de frase = pontuação seguida de espaço. Assim "3.5" não é cortado.
FIM_DE_FRASE = re.compile(r"[.!?;]+\s")

FERRAMENTAS = [{
    "type": "function",
    "function": {
        "name": "executar_comando",
        "description": (
            "Executa uma ação no computador. Formatos aceitos: "
            "'abre X' (programa, site ou pasta); 'pesquisa X'; "
            "'pesquisa X no youtube'; 'toca X'; 'pausa'; 'proxima musica'; "
            "'musica anterior'; 'volume 30'; 'aumenta o volume'; "
            "'abaixa o volume'; 'mudo'; 'timer de 10 minutos'; "
            "'cancela o timer'; 'me lembra de X em 10 minutos'; 'anota X'; "
            "'abre anotacoes'; 'previsao do tempo'; 'que horas sao'; "
            "'que dia e hoje'; 'bloqueia a tela'; 'lembra que X' "
            "(guarda um fato sobre Marco, só quando ele pedir)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "comando": {
                    "type": "string",
                    "description": "Um único comando em um dos formatos aceitos"
                }
            },
            "required": ["comando"]
        }
    }
}]

historico = []

ultimo_cerebro = ""   # quem respondeu por último, para o painel


def separar_frase(trecho, primeira=False):
    """Devolve (frase pronta ou None, resto).

    A primeira parte sai mais curta, para a voz começar logo.
    """

    achou = FIM_DE_FRASE.search(trecho)

    if achou:
        return trecho[:achou.end()].strip(), trecho[achou.end():]

    if primeira:
        virgula = trecho.find(", ", 18)

        if virgula >= 0:
            return trecho[:virgula + 1].strip(), trecho[virgula + 2:]

    if len(trecho) >= 65:
        virgula = trecho.rfind(", ")

        if virgula >= 40:
            return trecho[:virgula + 1].strip(), trecho[virgula + 2:]

    return None, trecho


def montar_mensagens(pergunta, regras):
    sistema = PERSONALIDADE + regras
    sistema += f"\nHoje é {datetime.now():%d/%m/%Y}.\n"

    fatos = memoria.listar()

    if fatos:
        sistema += "\nO que Marco pediu para você lembrar:\n"
        sistema += "\n".join(f"- {fato}" for fato in fatos)

    return [
        {"role": "system", "content": sistema},
        *historico,
        {"role": "user", "content": pergunta}
    ]


def conversar_ollama(mensagens):
    """IA do próprio PC, usada quando o Groq não atende."""

    requisicao = urllib.request.Request(
        URL_OLLAMA,
        data=json.dumps({
            "model": MODELO,
            "messages": mensagens,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": 0.4,
                "num_predict": 400,
                "num_ctx": 4096
            }
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    try:
        resposta = urllib.request.urlopen(requisicao, timeout=60)

    except urllib.error.HTTPError as erro:
        detalhe = erro.read().decode("utf-8", "replace")
        raise RuntimeError(f"O Ollama recusou o pedido: {detalhe}") from erro

    except urllib.error.URLError as erro:
        raise RuntimeError(
            "Não consegui conectar ao Ollama. Ele está aberto?"
        ) from erro

    with resposta:
        for linha in resposta:

            if not linha.strip():
                continue

            resultado = json.loads(linha)

            if "error" in resultado:
                raise RuntimeError(resultado["error"])

            palavra = resultado.get("message", {}).get("content", "")

            if palavra:
                yield ("texto", palavra)


def gerar(pergunta):
    global ultimo_cerebro
    ultimo_cerebro = "Groq"

    try:
        yield from nuvem.conversar(
            montar_mensagens(pergunta, REGRAS_ACOES), FERRAMENTAS
        )

    except nuvem.SemNuvem as motivo:
        ultimo_cerebro = "IA do PC"
        print(f"[usando a IA do PC: {motivo}]")
        yield from conversar_ollama(
            montar_mensagens(pergunta, REGRAS_SEM_ACOES)
        )


def pensar(pergunta):

    inicio = time.perf_counter()
    resposta_completa = ""
    trecho = ""
    primeira = True

    for tipo, *conteudo in gerar(pergunta):

        if not resposta_completa:
            tempo = time.perf_counter() - inicio
            print(f"\nIA respondeu em {tempo:.2f}s")
            print("Jarvis: ", end="")

        if tipo == "acao":
            comando = str(conteudo[1].get("comando", ""))
            resultado = executar(comando) if comando else None
            palavra = resultado or "Isso eu ainda não sei fazer, senhor."

            if resposta_completa:
                palavra = " " + palavra

            print(f"{palavra} [{comando}]", end="", flush=True)
        else:
            palavra = conteudo[0]
            print(palavra, end="", flush=True)

        resposta_completa += palavra
        trecho += palavra

        frase, trecho = separar_frase(trecho, primeira)

        if frase:
            primeira = False
            yield frase

    print()

    if trecho.strip():
        yield trecho.strip()

    if not resposta_completa.strip():
        raise RuntimeError("A IA não retornou texto.")

    historico.extend([
        {"role": "user", "content": pergunta},
        {"role": "assistant", "content": resposta_completa}
    ])

    del historico[:-MAX_HISTORICO]
