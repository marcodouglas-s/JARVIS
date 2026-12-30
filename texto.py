"""Funções de texto: comparar o que foi dito e preparar o que será falado."""

import re
import unicodedata


def normalizar(texto):
    """Minúsculas, sem acento e sem pontuação (mantém o ponto de g1.com)."""
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"(?<=\w)\.(?=\w)", "\0", texto)
    texto = re.sub(r"[^\w\s\0]", " ", texto).replace("\0", ".")

    return " ".join(texto.split())


# DIVISÃO EM FRASES

ABREVIACOES = {
    "sr", "sra", "srs", "dr", "dra", "drs", "prof", "profa", "eng", "av", "r",
    "ex", "etc", "obs", "pág", "pag", "p", "pp", "nº", "n", "núm", "art", "vol",
    "cap", "fig", "tel", "ltda", "cia", "aprox", "máx", "mín", "min", "seg",
    "vs", "jr", "sto", "sta", "gov", "dep", "sen", "gen", "cel",
    "jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out",
    "nov", "dez"
}

_LIGACAO = re.compile(
    r" (?:onde|porque|pois|mas|embora|enquanto|quando|cuj[oa]s?|portanto) "
)
_FIM = re.compile(r"([.!?;…]+[\"”’)]*)(\s+)")


def _termina_frase(antes, sinal, depois):
    """O sinal encerra uma frase, ou é abreviação, número ou inicial?"""
    if sinal[0] != ".":
        return True

    palavra = re.search(r"([\w.ºª]+)$", antes)
    palavra = palavra[1].lower() if palavra else ""

    if palavra in ABREVIACOES or re.fullmatch(r"(?:\w\.)*\w", palavra):
        # "etc." no fim de uma frase é seguido de maiúscula
        return palavra == "etc" and depois[:1].isupper()

    if palavra.isdigit():
        # "1. Primeiro item" não é fim de frase; "Foi em 1998. Depois" é
        inicio = antes[:-len(palavra)].rstrip()
        return bool(inicio) and inicio[-1] not in ".!?:;\n"

    return True


def separar_frase(trecho, primeira=False):
    """Devolve (parte pronta para falar ou None, resto).

    A primeira parte pode sair numa vírgula, para a voz começar logo.
    """
    for achou in _FIM.finditer(trecho):
        antes, depois = trecho[:achou.start()], trecho[achou.end():]

        # Para decidir sobre uma abreviação é preciso ver o que vem depois
        if not depois and achou[1][0] == "." and re.search(
            r"(?:^|\W)(?:etc|\w)$", antes, re.I
        ):
            return None, trecho

        if _termina_frase(antes, achou[1], depois):
            return trecho[:achou.end()].strip(), depois

    if primeira:
        # Exige um trecho com sentido: "Um buraco negro é uma região, ..."
        for achou in re.finditer(r"[,:—]\s+", trecho):
            if achou.start() >= 24:
                return trecho[:achou.end()].strip(), trecho[achou.end():]

        # Frase longa sem vírgula: para antes de "onde", "porque", "mas"...
        # A vírgula acrescentada faz a voz entoar que a frase continua
        achou = _LIGACAO.search(trecho, 26)

        if achou and len(trecho) >= achou.end() + 8:
            return trecho[:achou.start()].strip() + ",", trecho[achou.start() + 1:]

    if len(trecho) >= 110:
        virgula = trecho.rfind(", ")

        if virgula >= 50:
            return trecho[:virgula + 1].strip(), trecho[virgula + 2:]

    return None, trecho


# PREPARO PARA A VOZ

_EMOJIS = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]"
)


def limpar_para_fala(texto):
    """Tira o que não deve ser lido em voz alta."""
    texto = re.sub(r"```.*?(?:```|$)", " trecho de código ", texto, flags=re.S)
    texto = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto)

    def endereco(achou):
        site = re.sub(r"^www\.", "", achou[1])
        return site + achou[2]

    texto = re.sub(r"https?://([^\s/)]+)[^\s)]*?([.,;!?]?)(?=\s|\)|$)",
                   endereco, texto)
    texto = _EMOJIS.sub("", texto)
    texto = re.sub(r"^\s*(?:#+|[-*•]|\d+[.)])\s+", "", texto, flags=re.M)
    texto = re.sub(r"[*#_`~|]", "", texto)

    # Valores e medidas por extenso
    texto = re.sub(r"R\$\s*(\d[\d.]*)(?:,00)?(?![,\d])", r"\1 reais", texto)
    texto = re.sub(r"R\$\s*(\d[\d.]*),(\d\d)", r"\1 reais e \2 centavos", texto)
    texto = re.sub(r"(\d)\s*°\s*C\b", r"\1 graus", texto)
    texto = re.sub(r"(\d)\s*km/h\b", r"\1 quilômetros por hora", texto)
    texto = re.sub(r"\b(\d{1,2})h(\d{2})\b", r"\1 e \2", texto)

    texto = texto.replace("JARVIS", "Jarvis").replace("Avinor", "Avinór")

    return " ".join(texto.split())


# INTENÇÕES CURTAS

_INTERROMPER = re.compile(
    r"^(?:(?:pode |ja )?(?:pare|para|parar|parou)(?: ai| agora| de falar| por favor| com isso)*"
    r"|chega(?: disso| por hoje| ja)?|silencio|quieto|cala a boca|fica quieto"
    r"|esper[ae]r?(?: ai| um pouco| um momento| um minuto)*|perai|pera(?: ai)?"
    r"|[bd]ei(?:xa|xe|jo) (?:e |ta )?(?:pra|para|ta) la|(?:vai|vale|pai) de falar|esquece(?: isso)?|cancela(?: isso)?|ta bom(?: ja)?"
    r"|ja (?:entendi|chega)|pode calar)$"
)


def eh_interrupcao(texto):
    """"Pare", "chega", "silêncio", "deixa pra lá"... e pequenas repetições."""
    limpo = normalizar(texto)

    if _INTERROMPER.match(limpo):
        return True

    # "para, para", "chega, pode parar", "não, espera"
    partes = [normalizar(p) for p in re.split(r"[,.!?;]+", texto)]
    partes = [p for p in partes if p and p not in ("nao", "ei", "ok", "jarvis")]

    return bool(partes) and all(_INTERROMPER.match(p) for p in partes)


_CONTINUA = {
    "e", "ou", "mas", "que", "de", "do", "da", "dos", "das", "em", "no", "na",
    "nos", "nas", "para", "pra", "com", "por", "pelo", "pela", "o", "a", "os",
    "as", "um", "uma", "se", "porque", "quando", "como", "meu", "minha", "sobre",
    "entre", "ate", "ao", "seu", "sua", "tipo", "entao", "qual", "quais"
}


def parece_incompleta(texto):
    """A pessoa parou no meio ("abre o...")? Então vale esperar mais um pouco."""
    palavras = normalizar(texto).split()

    if not palavras:
        return False

    return texto.rstrip().endswith(("...", "…", ",")) or (
        palavras[-1] in _CONTINUA and not texto.rstrip().endswith(("?", "!"))
    )
