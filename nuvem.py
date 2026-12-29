"""Acesso ao Groq (IA e reconhecimento de voz pela internet)."""

import json
import os
import urllib.error
import urllib.request
import uuid

URL = "https://api.groq.com/openai/v1"

# Se o limite diário de um modelo acabar, tenta o próximo
MODELOS_IA = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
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


class SemNuvem(Exception):
    """O Groq não pôde atender: hora de usar a IA do próprio PC."""


def _pedir(caminho, corpo, tipo, timeout):
    requisicao = urllib.request.Request(
        URL + caminho,
        data=corpo,
        headers={
            "Authorization": f"Bearer {CHAVE}",
            "Content-Type": tipo,
            "User-Agent": "Jarvis/4.0"
        }
    )

    return urllib.request.urlopen(requisicao, timeout=timeout)


def _tentar(modelos, montar, caminho, timeout):
    if not CHAVE:
        raise SemNuvem("chave do Groq não encontrada")

    motivo = ""

    for modelo in modelos:
        corpo, tipo = montar(modelo)

        try:
            return _pedir(caminho, corpo, tipo, timeout)

        except urllib.error.HTTPError as erro:
            if erro.code == 401:
                raise SemNuvem("o Groq recusou a chave") from erro

            if erro.code == 429:
                motivo = "limite de uso do Groq atingido"
            else:
                detalhe = erro.read().decode("utf-8", "replace")[:200]
                motivo = f"erro {erro.code} do Groq: {detalhe}"

        except OSError as erro:
            raise SemNuvem("sem conexão com o Groq") from erro

    raise SemNuvem(motivo)


def conversar(mensagens, ferramentas):
    """Gera ("texto", pedaço) e, no fim, ("acao", nome, argumentos)."""

    def montar(modelo):
        return json.dumps({
            "model": modelo,
            "messages": mensagens,
            **({"tools": ferramentas} if ferramentas else {}),
            "stream": True,
            "temperature": 0.4,
            "max_completion_tokens": 1200,
            "reasoning_effort": "low",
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


def transcrever(wav):
    """Recebe um WAV em bytes e devolve o texto."""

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
            f'--{limite}\r\nContent-Disposition: form-data; name="{nome}"'
            f"\r\n\r\n{valor}\r\n".encode("utf-8")
            for nome, valor in campos.items()
        )
        corpo += (
            f'--{limite}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="fala.wav"\r\nContent-Type: audio/wav\r\n\r\n'
        ).encode("utf-8") + wav + f"\r\n--{limite}--\r\n".encode("utf-8")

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
