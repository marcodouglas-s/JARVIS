"""A inteligência do Jarvis: decide quem responde e entrega frase por frase."""

import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from datetime import datetime

import memoria
import nuvem

from automacao import executar
from config import MODELO, NOME_USUARIO, URL_OLLAMA, ajustes
from personalidade import frase, instrucoes
from texto import separar_frase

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
            "'abre anotacoes'; 'previsao do tempo'; 'uso da memoria ram'; "
            "'uso do processador'; 'bloqueia a tela'; 'lembra que X' "
            f"(guarda um fato sobre {NOME_USUARIO}, só quando ele pedir)."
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

OPCOES_OLLAMA = {"temperature": 0.6, "num_predict": 300, "num_ctx": 4096}

conversa = memoria.Conversa()
quem_respondeu = ""
porque_no_pc = ""             # motivo de não ter usado a nuvem, para o painel


def montar_mensagens(pergunta, na_nuvem):
    """Instruções fixas, conversa recente e, por último, o que muda.

    A ordem importa: a IA do PC só relê a partir do primeiro ponto diferente.
    """
    contexto = [f"hoje é {datetime.now():%d/%m/%Y, %Hh%M}"]
    contexto += memoria.relevantes(pergunta, com_trabalho=not na_nuvem)

    return [
        {"role": "system", "content": instrucoes(com_acoes=na_nuvem)},
        *conversa.mensagens(para_nuvem=na_nuvem),
        {"role": "user", "content": (
            f"[Contexto, use só se ajudar: {'; '.join(contexto)}]\n{pergunta}"
        )}
    ]


# IA DO PC

def _pedir_ollama(mensagens, opcoes, timeout):
    requisicao = urllib.request.Request(
        URL_OLLAMA,
        data=json.dumps({
            "model": MODELO, "messages": mensagens, "stream": True,
            "keep_alive": "30m", "options": opcoes
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    return urllib.request.urlopen(requisicao, timeout=timeout)


def _ligar_ollama():
    """Tenta iniciar o Ollama se ele estiver fechado."""
    programa = shutil.which("ollama")

    if not programa:
        return False

    subprocess.Popen(
        [programa, "serve"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    raiz = URL_OLLAMA.split("/api/")[0]

    for _ in range(20):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(raiz, timeout=1).close()
            return True
        except OSError:
            continue

    return False


def conversar_ollama(mensagens, cancelado):
    try:
        resposta = _pedir_ollama(mensagens, OPCOES_OLLAMA, 90)

    except urllib.error.HTTPError as erro:
        detalhe = erro.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"O Ollama recusou o pedido: {detalhe}") from erro

    except urllib.error.URLError as erro:
        print("[o Ollama está fechado; tentando abrir]")

        if cancelado.is_set() or not _ligar_ollama():
            raise RuntimeError(
                "A IA deste PC não respondeu. O Ollama está instalado e aberto?"
            ) from erro

        resposta = _pedir_ollama(mensagens, OPCOES_OLLAMA, 90)

    with resposta:
        for linha in resposta:
            if cancelado.is_set():
                return

            if not linha.strip():
                continue

            resultado = json.loads(linha)

            if "error" in resultado:
                raise RuntimeError(resultado["error"])

            palavra = resultado.get("message", {}).get("content", "")

            if palavra:
                yield ("texto", palavra)


def aquecer():
    """No modo local, carrega o modelo e já deixa as instruções lidas."""
    if nuvem.disponivel():
        nuvem.aquecer()
        return

    def carregar():
        try:
            with _pedir_ollama(
                montar_mensagens("Olá", na_nuvem=False)[:1]
                + [{"role": "user", "content": "Olá"}],
                {**OPCOES_OLLAMA, "num_predict": 1}, 180
            ) as resposta:
                resposta.read()
        except OSError:
            pass             # se estiver fechado, tenta abrir na primeira pergunta

    threading.Thread(target=carregar, daemon=True).start()


# RESPOSTA

def _gerar(pergunta, cancelado, so_local):
    global quem_respondeu, porque_no_pc

    if nuvem.disponivel() and not so_local:
        quem_respondeu = "Groq"

        try:
            yield from nuvem.conversar(
                montar_mensagens(pergunta, na_nuvem=True), FERRAMENTAS
            )
            return

        except nuvem.SemNuvem as motivo:
            print(f"[usando a IA do PC: {motivo}]")
            porque_no_pc = str(motivo)
    else:
        porque_no_pc = "assunto de trabalho" if so_local else ""

    quem_respondeu = "IA do PC"
    yield from conversar_ollama(
        montar_mensagens(pergunta, na_nuvem=False), cancelado
    )


def pensar(pergunta, turno, medicao):
    """Entrega a resposta em trechos prontos para falar."""
    # Assunto de trabalho não vai para a nuvem
    so_local = memoria.eh_trabalho(pergunta)
    reservada = so_local or ajustes["modo"] == "local"
    resposta = ""
    trecho = ""
    primeira = True
    gerador = _gerar(pergunta, turno.cancelado, so_local)

    try:
        for tipo, *conteudo in gerador:

            if turno.cancelado.is_set():
                break

            medicao.marcar("token")

            if tipo == "acao":
                comando = str(conteudo[1].get("comando", ""))
                resultado = executar(comando, da_ia=True) if comando else None
                palavra = resultado or frase("nao_sei")
                # Se a IA já disse algo, não repete o anúncio da ação
                palavra = (" " if resposta else "") + palavra + " "
            else:
                palavra = conteudo[0]

            resposta += palavra
            trecho += palavra

            while not turno.cancelado.is_set():
                parte, trecho = separar_frase(trecho, primeira)

                if not parte:
                    break

                primeira = False
                yield parte

    finally:
        gerador.close()       # interrompido: fecha a conexão e para de gerar
        medicao.modo = "nuvem" if quem_respondeu == "Groq" else "local"

        if turno.cancelado.is_set():
            # Lembra só do que ele chegou a dizer
            resposta = " ".join(turno.falado) + " [interrompido]" if turno.falado else ""

        if resposta.strip():
            conversa.acrescentar(pergunta, resposta.strip(), so_local=reservada)

    if turno.cancelado.is_set():
        return

    if trecho.strip():
        yield trecho.strip()

    if not re.search(r"\w", resposta):
        raise RuntimeError("A IA não retornou texto.")
