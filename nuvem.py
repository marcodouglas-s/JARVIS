"""Acesso ao Groq (IA e reconhecimento de voz pela internet).

Só é usado se houver uma chave e o modo "nuvem" estiver ligado nos ajustes. No
modo "local", nenhuma função daqui abre conexão.
"""

import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.request
import uuid

from contextlib import contextmanager
from urllib.parse import urlsplit

from config import VERSAO, ajustes

URL = "https://api.groq.com/openai/v1"

# Cada modelo tem o seu próprio limite. Quando um está no fim, usa o próximo
MODELOS_IA = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
MODELOS_VOZ = ["whisper-large-v3", "whisper-large-v3-turbo"]


def _buscar_chave():
    chave = os.environ.get("GROQ_API_KEY", "")

    if not chave:
        # Lê direto do Windows, caso o terminal ainda não tenha atualizado
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as reg:
                chave = winreg.QueryValueEx(reg, "GROQ_API_KEY")[0]

        except (ImportError, OSError):
            pass

    return chave.strip()


CHAVE = _buscar_chave()


def disponivel():
    return bool(CHAVE) and ajustes["modo"] == "nuvem"


class SemNuvem(Exception):
    """O Groq não pôde atender: hora de usar a IA do próprio PC."""


# Conexões abertas ficam guardadas: abrir uma nova a cada pedido custa caro
VALIDADE = 45            # segundos que uma conexão parada ainda é usada

_seguranca = ssl.create_default_context()
_livres = []             # (conexão, momento em que ficou livre)
_trava = threading.Lock()
_esgotados = {}          # modelo -> momento em que o limite volta
_apertados = {}          # modelo -> momento em que a folga por minuto volta

FOLGA_MINIMA = 2500      # tokens que uma pergunta no meio da conversa pode gastar
ESPERA_MAXIMA = 5        # vale mais esperar isto do que usar a IA do PC


def _nova_conexao():
    partes = urlsplit(URL)

    if partes.scheme == "http":
        conexao = http.client.HTTPConnection(partes.netloc, timeout=8)
    else:
        proxy = urllib.request.getproxies().get("https")

        if proxy and not urllib.request.proxy_bypass(partes.hostname):
            endereco = urlsplit(proxy if "//" in proxy else "//" + proxy)
            conexao = http.client.HTTPSConnection(
                endereco.hostname, endereco.port or 8080,
                timeout=8, context=_seguranca
            )
            conexao.set_tunnel(partes.hostname)
        else:
            conexao = http.client.HTTPSConnection(
                partes.netloc, timeout=8, context=_seguranca
            )

    conexao.connect()

    return conexao


def _tirar_livre():
    """Chamar com a trava. Devolve uma conexão ainda válida, ou None."""
    while _livres:
        conexao, momento = _livres.pop()

        if time.monotonic() - momento < VALIDADE:
            return conexao

        conexao.close()

    return None


def aquecer():
    """Deixa uma conexão pronta enquanto a pessoa ainda está falando.

    Só abre a conexão: nenhum áudio ou texto é enviado aqui.
    """
    def abrir():
        with _trava:
            try:
                conexao = _tirar_livre() or _nova_conexao()
                _livres.append((conexao, time.monotonic()))

            except (OSError, http.client.HTTPException):
                pass

    if disponivel():
        threading.Thread(target=abrir, daemon=True).start()


def _enviar(caminho, corpo, tipo, timeout):
    """Devolve (conexão, resposta)."""

    while True:
        with _trava:
            conexao = _tirar_livre()

        reaproveitada = conexao is not None

        try:
            if not reaproveitada:
                conexao = _nova_conexao()

            conexao.sock.settimeout(timeout)
            conexao.request("POST", urlsplit(URL).path + caminho, corpo, {
                "Authorization": f"Bearer {CHAVE}",
                "Content-Type": tipo,
                "User-Agent": f"Jarvis/{VERSAO}"
            })

            return conexao, conexao.getresponse()

        except (OSError, http.client.HTTPException) as erro:
            if conexao:
                conexao.close()

            # O servidor pode ter fechado uma conexão guardada: tenta outra
            if not reaproveitada or isinstance(erro, TimeoutError):
                raise SemNuvem("sem conexão com o Groq") from erro


def _devolver(conexao, resposta):
    """Guarda a conexão para o próximo pedido, se ela puder ser usada."""
    if resposta.isclosed() and not resposta.will_close:
        with _trava:
            _livres.append((conexao, time.monotonic()))
    else:
        conexao.close()


def _segundos(texto):
    """Converte "7.66s", "2m59.5s" ou "850ms", como o Groq informa."""
    total = 0.0

    for numero, unidade in re.findall(r"([\d.]+)(ms|h|m|s)", texto or ""):
        total += float(numero) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unidade]

    return total


def _conferir_folga(modelo, cabecalhos):
    """Troca de modelo antes de o limite por minuto estourar, e não depois."""
    try:
        restam = int(cabecalhos.get("x-ratelimit-remaining-tokens", ""))
    except ValueError:
        return

    if restam < FOLGA_MINIMA:
        _apertados[modelo] = time.monotonic() + min(
            60, _segundos(cabecalhos.get("x-ratelimit-reset-tokens"))
        )


def _quando_volta(modelos):
    return min(_esgotados.get(m, 0) for m in modelos) - time.monotonic()


def _descrever_espera(segundos):
    if segundos < 90:
        return "volta em instantes"
    if segundos < 5400:
        return f"volta em {round(segundos / 60)} min"

    return f"volta em {round(segundos / 3600)} h"


@contextmanager
def _tentar(modelos, montar, caminho, timeout):
    if ajustes["modo"] != "nuvem":
        raise SemNuvem("modo local")

    if not CHAVE:
        raise SemNuvem("chave do Groq não encontrada")

    motivo = ""

    for rodada in range(2):
        volta = _quando_volta(modelos)

        if volta > ESPERA_MAXIMA or motivo:
            break

        if volta > 0:
            time.sleep(volta)

        # Primeiro os que têm folga no limite por minuto
        for modelo in sorted(
            modelos, key=lambda m: time.monotonic() < _apertados.get(m, 0)
        ):
            if time.monotonic() < _esgotados.get(modelo, 0):
                continue

            corpo, tipo = montar(modelo)
            conexao, resposta = _enviar(caminho, corpo, tipo, timeout)

            try:
                if resposta.status == 200:
                    _conferir_folga(modelo, resposta.headers)
                    yield resposta
                    return

                detalhe = resposta.read().decode("utf-8", "replace")[:200]

            finally:
                _devolver(conexao, resposta)

            if resposta.status == 401:
                raise SemNuvem("o Groq recusou a chave")

            if resposta.status == 429:
                # Não perde tempo com este modelo até o limite voltar
                try:
                    pausa = float(resposta.headers.get("retry-after", 20))
                except ValueError:
                    pausa = 20

                _esgotados[modelo] = time.monotonic() + pausa
            else:
                motivo = f"erro {resposta.status} do Groq: {detalhe}"

    volta = _quando_volta(modelos)

    raise SemNuvem(motivo or (
        f"limite do Groq, {_descrever_espera(volta)}" if volta > 0
        else "limite do Groq"
    ))


def conversar(mensagens, ferramentas):
    """Gera ("texto", pedaço) e, no fim, ("acao", nome, argumentos)."""

    def montar(modelo):
        return json.dumps({
            "model": modelo,
            "messages": mensagens,
            **({"tools": ferramentas} if ferramentas else {}),
            "stream": True,
            "temperature": 0.4,
            "max_completion_tokens": 700,
            "reasoning_effort": "none" if modelo.startswith("qwen") else "low",
            "include_reasoning": False
        }).encode("utf-8"), "application/json"

    acoes = {}

    with _tentar(MODELOS_IA, montar, "/chat/completions", 20) as resposta:

        for linha in resposta:
            linha = linha.decode("utf-8").strip()

            if not linha.startswith("data:"):
                continue

            linha = linha[5:].strip()

            if linha == "[DONE]":
                resposta.read()   # termina a leitura para reaproveitar a conexão
                break

            evento = json.loads(linha)

            if evento.get("error"):
                raise RuntimeError(evento["error"].get("message", "erro no Groq"))

            if not evento.get("choices"):
                continue

            delta = evento["choices"][0].get("delta") or {}

            if delta.get("content"):
                yield ("texto", delta["content"])

            for parte in delta.get("tool_calls") or []:
                acao = acoes.setdefault(parte.get("index", 0), ["", ""])
                funcao = parte.get("function") or {}
                acao[0] += funcao.get("name") or ""
                acao[1] += funcao.get("arguments") or ""

    for nome, argumentos in acoes.values():
        try:
            yield ("acao", nome, json.loads(argumentos or "{}"))
        except json.JSONDecodeError:
            yield ("acao", nome, {})


def transcrever(som, nome="fala.wav", tipo_do_som="audio/wav"):
    """Recebe o som em bytes e devolve o texto."""

    def montar(modelo):
        limite = uuid.uuid4().hex
        campos = {
            "model": modelo,
            "language": "pt",
            "response_format": "json",
            "temperature": "0",
            "prompt": "Jarvis, abre o YouTube."
        }
        corpo = b"".join(
            f'--{limite}\r\nContent-Disposition: form-data; name="{campo}"'
            f"\r\n\r\n{valor}\r\n".encode("utf-8")
            for campo, valor in campos.items()
        )
        corpo += (
            f'--{limite}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{nome}"\r\nContent-Type: {tipo_do_som}\r\n\r\n'
        ).encode("utf-8") + som + f"\r\n--{limite}--\r\n".encode("utf-8")

        return corpo, f"multipart/form-data; boundary={limite}"

    with _tentar(MODELOS_VOZ, montar, "/audio/transcriptions", 10) as resposta:
        return json.loads(resposta.read())["text"].strip()


if __name__ == "__main__":
    print("Testando o Groq...")

    try:
        texto = "".join(
            parte[1] for parte in conversar(
                [{"role": "user", "content": "Diga apenas: conexão funcionando."}],
                []
            ) if parte[0] == "texto"
        )
        print(f"OK! Resposta: {texto}")

    except SemNuvem as erro:
        print(f"Não funcionou: {erro}")
