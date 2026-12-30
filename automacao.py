"""Ações do Jarvis no computador.

interpretar(texto) reconhece um comando sem executar nada.
executar(texto) faz e devolve a frase que o Jarvis deve falar, ou None se o
texto não for um comando (aí quem responde é a IA).

Só roda o que está programado aqui. A IA pode pedir um destes comandos, mas
nunca executa nada por conta própria nem confirma operações sensíveis.
"""

import ast
import ctypes
import difflib
import json
import os
import re
import subprocess
import threading
import time
import webbrowser

from collections import namedtuple
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import memoria
import sistema

from personalidade import ajustar, frase
from texto import normalizar


# PERSONALIZE AQUI (nomes em minúsculas e sem acento)
SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "navegador": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "email": "https://mail.google.com",
    "agenda": "https://calendar.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "github": "https://github.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
}

# Como você fala -> nome do programa no Menu Iniciar
APELIDOS = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "chrome": "google chrome",
    "edge": "microsoft edge",
    "zap": "whatsapp",
}

PROGRAMAS_WINDOWS = {
    "calculadora": "calc.exe",
    "bloco de notas": "notepad.exe",
    "explorador de arquivos": "explorer.exe",
    "gerenciador de tarefas": "taskmgr.exe",
    "paint": "mspaint.exe",
}

PASTAS = {
    "downloads": "shell:Downloads",
    "documentos": "shell:Personal",
    "area de trabalho": "shell:Desktop",
    "imagens": "shell:My Pictures",
}

ANOTACOES = Path(__file__).resolve().parent / "anotacoes.txt"


# NÚMEROS

NUMEROS = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4,
    "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
    "onze": 11, "doze": 12, "treze": 13, "quatorze": 14, "catorze": 14,
    "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18,
    "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40,
    "cinquenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80,
    "noventa": 90, "cem": 100,
}

_DEZENAS = "vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa"
_UNIDADES = "um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove"
NUMERO = (rf"(\d+|(?:{_DEZENAS}) e (?:{_UNIDADES})|"
          + "|".join(sorted(NUMEROS, key=len, reverse=True)) + ")")


def numero(texto):
    if texto.isdigit():
        return int(texto)

    return sum(NUMEROS[parte] for parte in texto.split(" e "))


# PROGRAMAS INSTALADOS

_programas = {}
_programas_prontos = threading.Event()


def _carregar_programas():
    try:
        saida = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                "ConvertTo-Json -Compress @(Get-StartApps)"
            ],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        ).stdout.decode("utf-8", "replace")

        for app in json.loads(saida):
            nome = normalizar(app["Name"])

            if not re.search(r"uninstall|desinstalar", nome):
                _programas[nome] = (app["Name"], app["AppID"])

    except Exception as erro:
        print(f"Não consegui listar os programas instalados: {erro}")

    finally:
        _programas_prontos.set()


def preparar():
    """Lê a lista de programas instalados, sem atrasar o início."""
    threading.Thread(target=_carregar_programas, daemon=True).start()


def _achar_programa(nome):
    _programas_prontos.wait(timeout=5)

    if nome in _programas:
        return _programas[nome]

    # "photoshop" encontra "adobe photoshop 2026"
    palavras = set(nome.split())
    contem = [p for p in _programas if palavras <= set(p.split())]

    if contem:
        return _programas[min(contem, key=len)]

    return None


def _achar_parecido(nome):
    """Para quando o reconhecimento de voz erra uma letra."""
    opcoes = [*_programas, *SITES]
    parecido = difflib.get_close_matches(nome, opcoes, n=1, cutoff=0.8)

    return parecido[0] if parecido else None


# AÇÕES

def _abrir_no_explorer(alvo):
    subprocess.Popen(["explorer.exe", alvo])


def _abrir_site(url):
    webbrowser.open(url)


def _tecla(codigo, vezes=1):
    for _ in range(vezes):
        ctypes.windll.user32.keybd_event(codigo, 0, 0, 0)
        ctypes.windll.user32.keybd_event(codigo, 0, 2, 0)


def _abrir_um(nome):
    """Abre um item e devolve o nome dele, ou None se não encontrou."""

    nome = re.sub(
        r"^(?:(?:o|a|os|as|meu|minha|um|uma|site|programa|aplicativo|app|"
        r"pasta|do|da|de|dos|das)\s+)+", "", nome
    )
    nome = APELIDOS.get(nome, nome)

    if nome in PASTAS:
        _abrir_no_explorer(PASTAS[nome])
        return nome

    if re.fullmatch(r"[\w-]+(\.[\w-]+)*\.[a-z]{2,}", nome):
        _abrir_site("https://" + nome)
        return nome

    # Nome exato de site vem antes de busca parcial:
    # "google" é o site, não o "Google Chrome"
    if nome in SITES and nome not in _programas:
        _abrir_site(SITES[nome])
        return nome

    programa = _achar_programa(nome)

    if programa:
        _abrir_no_explorer("shell:AppsFolder\\" + programa[1])
        return programa[0]

    if nome in PROGRAMAS_WINDOWS:
        os.startfile(PROGRAMAS_WINDOWS[nome])
        return nome

    parecido = _achar_parecido(nome)

    if parecido:
        return _abrir_um(parecido)

    return None


def _nome_bonito(nome):
    """"youtube" vira "YouTube"; nomes de programas já vêm certos."""
    especiais = {"youtube": "YouTube", "whatsapp": "WhatsApp", "chatgpt": "ChatGPT",
                 "github": "GitHub", "area de trabalho": "Área de Trabalho"}

    return especiais.get(nome, nome if nome != nome.lower() or "." in nome
                         else nome.capitalize())


def _abrir(pedido):
    pedido = re.sub(r"\s+(?:pra|para) mim$|\s+por favor$|\s+ai$", "", pedido)
    aberto = _abrir_um(pedido)

    if aberto:
        return frase("abrir", nome=_nome_bonito(aberto))

    # "abre o youtube e o spotify"
    partes = re.split(r"\s+e\s+(?:abre |abra )?", pedido)

    if len(partes) > 1:
        resultado = [(p, _abrir_um(p)) for p in partes]
        abertos = [a for _, a in resultado if a]
        faltou = [p for p, a in resultado if not a]

        if abertos:
            resposta = frase("abrir", nome=" e ".join(map(_nome_bonito, abertos)))

            if faltou:
                resposta += f" Não encontrei {' nem '.join(faltou)}."

            return resposta

    return frase("nao_achei", nome=re.sub(r"^(?:o|a|os|as) ", "", pedido))


# TIMERS E LEMBRETES

_avisar = print
_timers = {}   # relógio -> {"nome", "fim"}


def configurar_aviso(funcao):
    """Define quem fala quando um timer termina."""
    global _avisar
    _avisar = funcao


def listar_timers():
    return sorted(_timers.values(), key=lambda t: t["fim"])


def _cancelar_timers():
    quantidade = len(_timers)

    for relogio in list(_timers):
        relogio.cancel()

    _timers.clear()

    if not quantidade:
        return "Não há nenhum timer ligado, senhor."

    return ("Timer cancelado, senhor." if quantidade == 1
            else f"Cancelei {quantidade} timers, senhor.")


UNIDADES = {"segundo": 1, "minuto": 60, "hora": 3600}
DURACAO = NUMERO + r" (segundo|minuto|hora)s?( e meia)?"


def _com_acentos(limpo, original):
    """Devolve o trecho como foi dito ("cafe" -> "café")."""
    dito = {normalizar(p): p.strip(".,!?;:") for p in original.split()}

    return " ".join(dito.get(palavra, palavra) for palavra in limpo.split())


def _timer(comando, original):
    achou = re.search(r"\b" + DURACAO, comando)

    if not achou:
        return ajustar("De quanto tempo, senhor? Diga, por exemplo, timer de dez minutos.")

    quantidade = numero(achou[1])
    unidade = achou[2]
    segundos = quantidade * UNIDADES[unidade]

    if achou[3]:
        segundos += UNIDADES[unidade] // 2

    if segundos <= 0:
        return ajustar("Esse tempo já acabou, senhor.")

    duracao = f"{quantidade} {unidade}{'s' if quantidade != 1 else ''}"
    duracao += achou[3] or ""

    # "me lembra de tirar o frango em 10 minutos" -> "tirar o frango"
    assunto = ""

    if re.search(r"\b(?:lembr|avis)\w*", comando):
        assunto = comando[:achou.start()] + " " + comando[achou.end():]
        assunto = re.sub(r"\b(?:daqui a|daqui|em|dentro de)\s*(?=\s|$)", " ",
                         assunto, count=1)
        assunto = re.sub(r"^.*?\b(?:lembr|avis)\w*\s+(?:me\s+)?", "", assunto)
        assunto = re.sub(r"^\s*(?:de|que|para|pra)\s+", "", assunto)
        assunto = _com_acentos(assunto, original)

    aviso = (
        f"Senhor, lembrete: {assunto}."
        if assunto else f"Senhor, o tempo de {duracao} acabou."
    )
    aviso = ajustar(aviso)

    def terminou():
        _timers.pop(relogio, None)
        _avisar(aviso)

    relogio = threading.Timer(segundos, terminou)
    relogio.daemon = True
    _timers[relogio] = {
        "nome": assunto or f"Timer de {duracao}",
        "fim": time.time() + segundos
    }
    relogio.start()

    return frase("lembrete" if assunto else "timer", duracao=duracao)


# COMANDOS

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
        "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]

EDUCACAO = re.compile(
    r"^(?:(?:por favor|entao|agora|ei|hey|oi|ola|voce|pode|poderia|consegue|"
    r"da pra|da para|quero que voce|preciso que voce|eu quero que voce)\s+)+"
)

# "fechado": o comando está completo e nada que venha depois o mudaria.
# Assim o Jarvis pode agir sem esperar o fim da pausa.
Comando = namedtuple("Comando", "nome fazer fechado", defaults=[False])


def _dizer_hora():
    agora = datetime.now()
    hora, minuto = agora.hour, agora.minute
    femininas = {1: "uma", 2: "duas", 21: "vinte e uma", 22: "vinte e duas"}

    if hora == 0:
        texto = "É meia-noite"
    elif hora == 12:
        texto = "É meio-dia"
    elif hora == 1:
        texto = "É uma hora"
    else:
        texto = f"São {femininas.get(hora, hora)} horas"

    if minuto:
        texto += f" e {minuto} minuto{'s' if minuto > 1 else ''}"

    return ajustar(texto + ", senhor.")


def _dizer_data():
    hoje = datetime.now()

    return ajustar(f"Hoje é {DIAS[hoje.weekday()]}, {hoje.day} de "
                   f"{MESES[hoje.month - 1]} de {hoje.year}, senhor.")


def _dizer_uso(qual):
    uso = sistema.uso_do_computador()

    if not uso:
        return ajustar("Falta um componente para isso, senhor. "
                       "Rode o instalar.bat de novo.")

    cpu, ram, usada, total = uso
    partes = []

    if qual != "ram":
        partes.append(f"o processador está em {cpu:.0f} por cento")

    if qual != "cpu":
        partes.append(f"a memória está em {ram:.0f} por cento, com "
                      f"{_decimal(usada)} de {_decimal(total)} gigas em uso")

    texto = " e ".join(partes)

    return ajustar(f"{texto[0].upper()}{texto[1:]}, senhor.")


def _decimal(valor):
    return f"{valor:.1f}".replace(".", ",").removesuffix(",0")


# Contas: resolvidas aqui, porque uma IA pequena erra aritmética

_OPERADORES = [
    (r"\belevado (?:a|ao)\b", "**"), (r"\b(?:mais|\+)\b", "+"),
    (r"\bmenos\b", "-"), (r"\b(?:vezes|multiplicado por|x)\b", "*"),
    (r"\b(?:dividido por|sobre)\b", "/"),
]


def _calcular(texto):
    """Resolve "sete vezes oito", "15% de 200", "3,5 + 2". None se não for conta."""
    conta = texto.lower().strip(" ?.!")
    conta = re.sub(r"(\d)\.(?=\d{3}\b)", r"\1", conta)          # 1.500
    conta = re.sub(r"(\d),(\d)", r"\1.\2", conta)               # 3,5
    conta = conta.replace("×", "*").replace("÷", "/").replace("^", "**")
    conta = re.sub(r"%", " por cento", conta).replace("três", "tres")
    conta = re.sub(r"(?<=\d)\s*x\s*(?=\d)", " * ", conta)

    for palavra, sinal in _OPERADORES:
        conta = re.sub(palavra, sinal, conta)

    conta = re.sub(r"(?<![\d.])" + NUMERO + r"(?![\d.])\b",
                   lambda a: str(numero(a[1])), conta)
    conta = re.sub(r"([\d.]+) por cento de ([\d.]+)", r"(\1/100*\2)", conta)

    if not re.fullmatch(r"[\d\s.+\-*/()]+", conta) or not re.search(r"\d\D+\d", conta):
        return None

    def valor(no):
        if isinstance(no, ast.Expression):
            return valor(no.body)
        if isinstance(no, ast.Constant) and isinstance(no.value, (int, float)):
            return no.value
        if isinstance(no, ast.UnaryOp) and isinstance(no.op, ast.USub):
            return -valor(no.operand)
        if isinstance(no, ast.BinOp):
            a, b = valor(no.left), valor(no.right)
            if isinstance(no.op, ast.Add):
                return a + b
            if isinstance(no.op, ast.Sub):
                return a - b
            if isinstance(no.op, ast.Mult):
                return a * b
            if isinstance(no.op, ast.Div):
                return a / b
            if isinstance(no.op, ast.Pow) and abs(a) <= 1000 and abs(b) <= 12:
                return a ** b
        raise ValueError

    try:
        resultado = valor(ast.parse(conta.strip(), mode="eval"))

    except ZeroDivisionError:
        return "impossivel"

    except (ValueError, SyntaxError, OverflowError):
        return None

    if isinstance(resultado, complex) or abs(resultado) > 1e15:
        return None

    return resultado


def _dizer_conta(resultado):
    if resultado == "impossivel":
        return ajustar("Divisão por zero, senhor. Nem eu.")

    exato = round(resultado, 2)
    texto = (f"{exato:,.0f}" if exato == int(exato) else f"{exato:,.2f}".rstrip("0"))
    texto = texto.replace(",", " ").replace(".", ",").replace(" ", ".")
    aproximado = "Aproximadamente " if abs(exato - resultado) > 1e-9 else ""

    return ajustar(f"{aproximado}{texto}, senhor.")


# Operações que pedem confirmação

_pendente = None      # (função, momento em que expira)
TEMPO_CONFIRMAR = 15


def _confirmar(pergunta, funcao):
    global _pendente
    _pendente = (funcao, time.monotonic() + TEMPO_CONFIRMAR)

    return ajustar(pergunta)


def esperando_confirmacao():
    return _pendente is not None and time.monotonic() < _pendente[1]


def _cancelar_pendente():
    global _pendente
    _pendente = None

    return ajustar("Cancelado, senhor.")


def _apagar_memoria():
    memoria.apagar_tudo()

    return ajustar("Memória apagada, senhor.")


def _dizer_memoria():
    fatos = memoria.listar()

    if not fatos:
        return ajustar("Ainda não guardei nada sobre o senhor.")

    resposta = "Eu me lembro do seguinte: " + "; ".join(
        f["texto"] for f in fatos[-8:]
    ) + "."

    if len(fatos) > 8:
        resposta += f" E mais {len(fatos) - 8}, que estão nos ajustes do painel."

    return resposta


def _guardar(fato, tipo=None):
    guardado = memoria.guardar(fato, tipo)

    if not guardado:
        return ajustar("Do que devo me lembrar, senhor?")

    # Confirma o conteúdo real para detectar um eventual erro de transcrição.
    # A fala fica curta mesmo quando a lembrança é longa.
    texto = guardado["texto"]
    trecho = texto if len(texto) <= 180 else texto[:177].rstrip() + "..."
    prefixo = "Guardado como assunto de trabalho" if guardado["tipo"] == "trabalho" else "Guardado"
    return ajustar(f"{prefixo}, senhor: {trecho}.")


def _consultar_projeto(descricao):
    """Consulta explícita, local, sem pedir à IA que adivinhe um nome."""
    termos = set(normalizar(descricao).split()) - {"de", "do", "da", "o", "a", "meu", "minha"}
    candidatos = []
    for fato in memoria.listar():
        palavras = set(normalizar(fato["texto"]).split())
        if "projeto" in palavras and termos <= palavras:
            if re.search(r"\b(?:se chama|chama se|nome|chamado|chamada)\b",
                         normalizar(fato["texto"])):
                candidatos.append(fato["texto"])
    if not candidatos:
        return ajustar("Não encontrei esse nome na minha memória, senhor.")
    if len(candidatos) == 1:
        return ajustar(f"Na minha memória, senhor: {candidatos[0]}.")
    return ajustar("Encontrei estas lembranças, senhor: " + "; ".join(candidatos[-3:]) + ".")


def _esquecer(fato):
    apagado = memoria.apagar(fato)

    return ajustar(f"Esqueci, senhor: {apagado}." if apagado
                   else "Não encontrei isso na minha memória, senhor.")


def _anotar(texto):
    nota = re.sub(r"^.*?\banot(?:ar|a|e)\b(?:\s+a[ií]\b)?[\s,:]*(?:que\s+)?",
                  "", texto, count=1, flags=re.I | re.S).strip()

    if not nota:
        return ajustar("O que devo anotar, senhor?")

    with open(ANOTACOES, "a", encoding="utf-8") as arquivo:
        arquivo.write(f"[{datetime.now():%d/%m/%Y %H:%M}] {nota}\n")

    return frase("anotado")


def _abrir_anotacoes():
    if not ANOTACOES.exists():
        return ajustar("O senhor ainda não tem anotações.")

    os.startfile(ANOTACOES)

    return ajustar("Aqui estão suas anotações, senhor.")


def _pesquisar(comando, original):
    busca = re.sub(r"^(?:pesquis[ae]r?|procur[ae]r?|busca|busque|buscar)\s+", "", comando)
    youtube = re.search(r"\b(?:no|do) youtube\b", busca)
    busca = re.sub(r"\b(?:no|do|na) (?:youtube|google|internet)\b", "", busca)
    busca = re.sub(r"^\s*(?:por|sobre)\s+", "", busca)
    busca = _com_acentos(busca, original)

    if not busca:
        return ajustar("O que devo pesquisar, senhor?")

    _abrir_site(("https://www.youtube.com/results?search_query=" if youtube
                 else "https://www.google.com/search?q=") + quote_plus(busca))

    return frase("pesquisa", nome=busca)


def _tocar_musica(comando, original):
    busca = re.sub(r"^(?:toca|toque|tocar)\s+|\s*\bno youtube\b", "", comando)
    busca = _com_acentos(busca, original)
    _abrir_site("https://www.youtube.com/results?search_query=" + quote_plus(busca))

    return frase("musica", nome=busca)


def _apertar(tecla, vezes=1, resposta="feito"):
    _tecla(tecla, vezes)

    return frase(resposta)


def _bloquear_tela():
    ctypes.windll.user32.LockWorkStation()

    return ajustar("Tela bloqueada, senhor.")


def _previsao(comando):
    _abrir_site("https://www.google.com/search?q=" + quote_plus(comando))

    return ajustar("Abri a previsão do tempo na tela, senhor.")


def _volume(comando):
    if re.match(r"(?:coloca |coloque |bota |deixa )?(?:n?o )?(?:som |volume |computador |pc )?"
                r"(?:no |em )?mudo$|(?:muta|mutar|silencia|silenciar|tira o mudo)"
                r"(?: (?:o |a )?(?:som|volume|computador|pc))?$", comando):
        return Comando("mudo", lambda: _apertar(0xAD), True)

    if not re.search(r"\b(?:volume|som)\b", comando):
        return None

    nivel = re.search(r"\b" + NUMERO + r"\b", comando)
    exato = nivel and re.search(r"\b(?:para|pra|em|no|a)\b", comando)
    sobe = re.search(r"\b(?:aument\w*|sobe|suba|subir|mais alto)\b", comando)
    desce = re.search(r"\b(?:abaix\w*|baix\w*|diminu\w*|reduz\w*|mais baixo)\b", comando)

    if (sobe or desce) and not exato:
        return Comando("volume", lambda: _apertar(
            0xAF if sobe else 0xAE, 5, "mais_alto" if sobe else "mais_baixo"
        ))

    if nivel and (sobe or desce or re.match(
        r"(?:o )?(?:volume|som|coloca|coloque|bota|poe|deixa)\b", comando
    )):
        valor = min(numero(nivel[1]), 100)

        def ajustar_volume():
            _tecla(0xAE, 50)            # zera (cada toque vale 2%)
            _tecla(0xAF, valor // 2)

            return frase("volume", valor=valor)

        return Comando("volume", ajustar_volume)

    return None


_SIM = re.compile(r"(?:sim|confirmo|confirmado|pode(?: apagar)?|isso|claro|com certeza)"
                  r"(?: (?:senhor|jarvis|pode|confirmo|apaga|apague))*$")
_NAO = re.compile(r"(?:nao|negativo|cancela|deixa pra la|deixa para la)\b")


def interpretar(texto, da_ia=False):
    """Reconhece o comando sem executar. Devolve um Comando ou None."""
    global _pendente

    comando = EDUCACAO.sub("", normalizar(texto))
    comando = re.sub(r"(?: por favor| pra mim| para mim| ai| agora)+$", "", comando)

    if not comando:
        return None

    if _pendente and not da_ia:
        if not esperando_confirmacao():
            _pendente = None
        elif _SIM.match(comando):
            return Comando("confirmar", _executar_pendente, True)
        elif _NAO.match(comando):
            return Comando("cancelar", _cancelar_pendente, True)

    # Hora e data
    if re.search(r"\bque horas (?:sao|e)\b|\bqual (?:e )?a hora\b|"
                 r"\bme (?:diz|fala) as horas\b", comando):
        if not re.search(r"\bem (?!ponto)\w+", comando):      # "que horas são em Tóquio"
            return Comando("hora", _dizer_hora, True)

    if re.search(r"\bque dia e hoje\b|\bqual (?:e )?a data(?: de hoje)?$|"
                 r"^data de hoje$|\bque dia da semana e hoje\b|"
                 r"^que dia da semana$|\bhoje e que dia\b", comando):
        return Comando("data", _dizer_data, True)

    # Computador
    if re.search(r"\b(?:uso|quanto|como|consumo|quantidade)\b", comando) and re.search(
        r"\b(?:memoria ram|ram|memoria do (?:computador|pc)|processador|cpu)\b", comando
    ) and not re.search(r"\b(?:funciona|serve|melhor|comprar|significa)\b", comando):
        cpu = re.search(r"\b(?:processador|cpu)\b", comando)
        ram = re.search(r"\b(?:ram|memoria)\b", comando)
        qual = "ambos" if cpu and ram else "cpu" if cpu else "ram"

        return Comando("uso", lambda: _dizer_uso(qual), True)

    # Contas
    conta = re.sub(r"^\W*(?:jarvis\W+)?(?:quanto (?:é|e|dá|da|são)|calcul[ae]r?|"
                   r"qual (?:é )?o resultado de)\s+", "", texto.strip(), flags=re.I)

    if conta != texto.strip():
        resultado = _calcular(conta)

        if resultado is not None:
            return Comando("conta", lambda: _dizer_conta(resultado))

    # Memória: "lembra que eu gosto de café" (sem prazo) não é lembrete
    achou = re.match(r"(?:se )?lembr[ae](?: se)?(?: de)?( no trabalho)? que\b", comando)

    if achou and not re.search(r"\b(?:em|daqui a|dentro de) " + DURACAO, comando):
        fato = re.sub(r"^.*?\blembr[ae](?:[- ]se)?(?: de)?(?: no trabalho)?\s+que\s+",
                      "", texto, count=1, flags=re.I | re.S)

        return Comando("lembrar", lambda: _guardar(
            fato, "trabalho" if achou[1] else None
        ))

    if re.search(r"\bo que (?:voce )?(?:lembra|sabe) (?:de|sobre) mim\b", comando):
        return Comando("memoria", _dizer_memoria, True)

    achou = re.fullmatch(
        r"(?:qual (?:e )?o nome do meu projeto|como (?:se )?chama (?:o )?meu projeto)"
        r"(?: (.+))?", comando
    )
    if achou:
        return Comando("consultar projeto", lambda: _consultar_projeto(achou[1] or ""))

    if re.match(r"(?:esquec[ae]|apag(?:a|ue)) (?:tudo|a memoria|sua memoria|"
                r"(?:toda )?a sua memoria)$", comando):
        return Comando("esquecer tudo", lambda: _confirmar(
            "Isso apaga tudo o que guardei, senhor, e não há como desfazer. Confirma?",
            _apagar_memoria
        ))

    achou = re.match(r"(?:se )?esquec[ae](?: de)? que (.+)", comando)

    if achou:
        return Comando("esquecer", lambda: _esquecer(achou[1]))

    # Timers, lembretes e anotações
    if re.match(r"(?:cancela|cancele|para|pare|apaga|apague)\s+(?:o |os |meu |meus )?"
                r"(?:timer|timers|temporizador|alarme|lembrete|lembretes)\b", comando):
        return Comando("cancelar timer", lambda: ajustar(_cancelar_timers()), True)

    if re.match(r"(?:me )?(?:lembr[ae]|avis[ae])(?: me)?\b", comando) or re.match(
        r"(?:(?:cria|crie|coloca|coloque|bota|inicia|inicie|marca|marque|faz|"
        r"faca|define|poe)\s+)?(?:um |o )?(?:timer|temporizador|alarme|cronometro)\b",
        comando
    ):
        return Comando("timer", lambda: _timer(comando, texto))

    if re.match(r"(?:anota|anote|anotar)\b", comando):
        return Comando("anotar", lambda: _anotar(texto))

    if re.match(r"(?:le|leia|ler|abre|abra|mostra)\s+(?:as |minhas |as minhas )?"
                r"(?:anotacoes|notas)$", comando):
        return Comando("anotacoes", _abrir_anotacoes, True)

    # Previsão do tempo: a IA não tem internet e inventaria
    if re.search(r"\bprevisao do tempo\b|\bvai chover\b|\bcomo (?:esta|ta) o tempo\b",
                 comando):
        return Comando("previsao", lambda: _previsao(comando))

    # Pesquisas e música
    if re.match(r"(?:pesquis[ae]r?|procur[ae]r?|busca|busque|buscar)\s+\w", comando):
        return Comando("pesquisar", lambda: _pesquisar(comando, texto))

    if re.match(r"(?:pausa|pause|pausar|despausa)(?: (?:a |o )?(?:musica|video|som))?$|"
                r"(?:continua|continue|para|pare|volta) (?:a |o )?(?:musica|video)$",
                comando):
        return Comando("pausar", lambda: _apertar(0xB3), True)

    if re.match(r"(?:proxima|passa|pula)(?: (?:a |de |essa )?(?:musica|faixa))?$", comando):
        return Comando("proxima", lambda: _apertar(0xB0), True)

    if re.match(r"(?:volta (?:a |uma )?(?:musica|faixa) anterior|"
                r"(?:musica|faixa) anterior|volta uma (?:musica|faixa))$", comando):
        return Comando("anterior", lambda: _apertar(0xB1), True)

    if re.match(r"(?:toca|toque|tocar)\s+\w", comando):
        return Comando("musica", lambda: _tocar_musica(comando, texto))

    volume = _volume(comando)

    if volume:
        return volume

    if re.match(r"(?:bloqueia|bloqueie|bloquear|tranca)\s+(?:a |o )?"
                r"(?:tela|computador|pc)$", comando):
        return Comando("bloquear", _bloquear_tela, True)

    # Abrir programas, sites e pastas
    achou = re.match(
        r"(?:me )?(?:abre|abra|abrir|abri|inicia|inicie|iniciar|executa|execute|"
        r"entra n[oa]|entre n[oa])\s+(.+)", comando
    )

    if achou:
        return Comando("abrir", lambda: _abrir(achou[1]))

    # Ações que ele ainda não faz: melhor avisar do que a IA fingir que fez
    if re.match(r"(?:fecha|feche|fechar|desliga|desligue|reinicia|reinicie|"
                r"apaga|apague|deleta|delete|exclui|instala|instale|envia|envie|"
                r"liga|ligue)\s+(?:o|a|os|as|um|uma|meu|minha)\b", comando):
        return Comando("nao sei", lambda: frase("nao_sei"))

    return None


def _executar_pendente():
    global _pendente
    funcao, _pendente = _pendente[0], None

    return funcao()


def executar(texto, da_ia=False):
    comando = interpretar(texto, da_ia)

    return comando.fazer() if comando else None


if __name__ == "__main__":
    preparar()
    print("Digite um comando (ENTER vazio para sair).")

    while texto_digitado := input("\n> ").strip():
        print(executar(texto_digitado) or "[não é comando: iria para a IA]")
