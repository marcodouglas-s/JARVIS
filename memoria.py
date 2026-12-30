"""Memória do Jarvis.

Temporária: a conversa atual, só na RAM. Some quando ele desliga.
Permanente: o que você pediu para lembrar, em memoria.json.

Cada lembrança é pessoal ou de trabalho. As de trabalho nunca são enviadas
para a nuvem.
"""

import difflib
import json
import re
import shutil
import threading
import time

from config import PASTA, ajustes, gravar_json
from texto import normalizar

ARQUIVO = PASTA / "memoria.json"
MAXIMO = 300

_trava = threading.RLock()


# PERMANENTE

def eh_trabalho(texto):
    """O texto fala de assuntos que não podem sair deste PC?"""
    limpo = f" {normalizar(texto)} "

    return any(
        f" {normalizar(palavra)} " in limpo or f" {normalizar(palavra)}s " in limpo
        for palavra in ajustes["palavras_trabalho"] if palavra.strip()
    )


def _novo(texto, tipo=None):
    return {
        "id": str(time.time_ns()),
        "texto": texto,
        "tipo": tipo if tipo in ("pessoal", "trabalho") else (
            "trabalho" if eh_trabalho(texto) else "pessoal"
        ),
        "criado": time.strftime("%Y-%m-%d"),
    }


def listar(tipo=None):
    with _trava:
        try:
            dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))

        except FileNotFoundError:
            return []

        except (OSError, ValueError):
            # Guarda o arquivo com defeito em vez de perder tudo
            try:
                ARQUIVO.replace(ARQUIVO.with_name("memoria.defeito.json"))
            except OSError:
                pass
            return []

        # Até a versão 5.2 era uma lista de textos
        if any(isinstance(fato, str) for fato in dados):
            copia = ARQUIVO.with_name("memoria.antiga.json")

            if not copia.exists():
                shutil.copy2(ARQUIVO, copia)

            dados = [
                {**_novo(fato), "id": str(time.time_ns() + i)}
                if isinstance(fato, str) else fato
                for i, fato in enumerate(dados)
            ]
            gravar_json(ARQUIVO, dados)

        return [f for f in dados if tipo is None or f["tipo"] == tipo]


def guardar(texto, tipo=None):
    texto = texto.strip(" .!?")

    if not texto:
        return None

    with _trava:
        fatos = listar()
        igual = next((f for f in fatos
                      if normalizar(f["texto"]) == normalizar(texto)), None)

        if igual:
            # Uma informação já guardada como pessoal pode ser reclassificada
            # como profissional. Nunca a rebaixa automaticamente.
            if (tipo == "trabalho" or eh_trabalho(texto)) and igual["tipo"] != "trabalho":
                igual["tipo"] = "trabalho"
                gravar_json(ARQUIVO, fatos)
            return igual

        fato = _novo(texto, tipo)
        gravar_json(ARQUIVO, (fatos + [fato])[-MAXIMO:])

        return fato


def corrigir(identificador, texto=None, tipo=None):
    with _trava:
        fatos = listar()

        for fato in fatos:
            if fato["id"] == identificador:
                if texto and texto.strip():
                    fato["texto"] = texto.strip()
                    if tipo not in ("pessoal", "trabalho") and eh_trabalho(fato["texto"]):
                        fato["tipo"] = "trabalho"
                if tipo in ("pessoal", "trabalho"):
                    fato["tipo"] = tipo

        gravar_json(ARQUIVO, fatos)


def excluir(identificador):
    with _trava:
        gravar_json(
            ARQUIVO, [f for f in listar() if f["id"] != identificador]
        )


def apagar(texto):
    """Apaga a lembrança mais parecida e devolve o texto dela, ou None."""
    with _trava:
        fatos = {normalizar(f["texto"]): f for f in listar()}
        parecido = difflib.get_close_matches(
            normalizar(texto), fatos, n=1, cutoff=0.7
        )

        if not parecido:
            return None

        fato = fatos[parecido[0]]
        excluir(fato["id"])

        return fato["texto"]


def apagar_tudo():
    with _trava:
        gravar_json(ARQUIVO, [])


_COMUNS = set(
    "que qual quais como quando onde quem porque para pra com sem por uma umas "
    "uns dos das nos nas ele ela isso esse essa este esta voce meu minha meus "
    "minhas seu sua mais menos muito pouco ser estar tem ter foi vai sao era "
    "gosto gosta sobre fala fale diga lembra sabe jarvis senhor favor".split()
)


def _palavras(texto):
    """Termos informativos, sem palavras genéricas de conversa."""
    return {p for p in normalizar(texto).split()
            if len(p) > 2 and p not in _COMUNS}


def _raizes(texto):
    """Agrupa pequenas variações de palavras, como projeto e projetos."""
    return {p[:5] for p in _palavras(texto)}


def relevantes(pergunta, com_trabalho, maximo=5):
    """Recupera lembranças pertinentes; não injeta fatos aleatórios na IA."""
    if maximo <= 0:
        return []
    fatos = [f for f in listar()
             if com_trabalho or f["tipo"] == "pessoal"]
    termos = _palavras(pergunta)
    raizes = _raizes(pergunta)
    pontos = []
    for i, fato in enumerate(fatos):
        palavras_fato = _palavras(fato["texto"])
        exatos = len(termos & palavras_fato)
        aproximados = len(raizes & _raizes(fato["texto"]))
        pontos.append((3 * exatos + aproximados, i))

    escolhidos = [i for p, i in sorted(pontos, reverse=True) if p][:maximo]
    pedido = normalizar(pergunta)
    # Só recorre a fatos sem coincidência quando há uma pergunta explícita
    # sobre a própria memória, e não em qualquer frase com "me" ou "meu".
    sobre_mim = re.search(
        r"\b(?:o que|quais informacoes) (?:voce )?(?:sabe|lembra|guardou)"
        r".*\b(?:mim|minha vida|meu perfil)\b", pedido
    )
    sobre_gostos = re.search(
        r"\b(?:o que eu gosto|do que eu gosto|quais (?:sao )?(?:os |as )?"
        r"(?:meus gostos|minhas preferencias))\b", pedido
    )
    if sobre_mim or sobre_gostos:
        for i in range(len(fatos) - 1, -1, -1):
            if len(escolhidos) >= maximo:
                break
            if i in escolhidos:
                continue
            if sobre_gostos and not re.search(
                r"\b(?:gosto|prefiro|preferencia|favorito|favorita|adoro)\b",
                normalizar(fatos[i]["texto"])
            ):
                continue
            escolhidos.append(i)
    return [fatos[i]["texto"] for i in escolhidos]


# TEMPORÁRIA

class Conversa:
    """As últimas trocas. Quando enche, esquece a metade mais antiga.

    Cortar em blocos, e não uma a uma, mantém igual o começo do que é
    enviado, e a IA do PC não precisa reler tudo a cada pergunta.
    """

    MAX_TROCAS = 6
    MAX_LETRAS = 2800
    MAX_RESPOSTA = 450        # uma explicação longa é lembrada pelo começo

    def __init__(self):
        self._trocas = []
        self._trava = threading.Lock()

    def acrescentar(self, pergunta, resposta, so_local=False):
        if len(resposta) > self.MAX_RESPOSTA:
            inicio = resposta[:self.MAX_RESPOSTA]
            resposta = inicio[:max(inicio.rfind(". "), 200) + 1] + " [...]"

        pergunta = pergunta[:1200]

        with self._trava:
            self._trocas.append((pergunta, resposta, so_local))
            tamanho = sum(len(p) + len(r) for p, r, _ in self._trocas)

            if len(self._trocas) > self.MAX_TROCAS or tamanho > self.MAX_LETRAS:
                self._trocas = self._trocas[-(len(self._trocas) // 2):]

    def mensagens(self, para_nuvem):
        """Trocas sobre trabalho feitas só no PC não vão para a nuvem."""
        with self._trava:
            return [
                {"role": papel, "content": conteudo}
                for pergunta, resposta, so_local in self._trocas
                if not (para_nuvem and so_local)
                for papel, conteudo in (("user", pergunta), ("assistant", resposta))
            ]

    def limpar(self):
        with self._trava:
            self._trocas.clear()
