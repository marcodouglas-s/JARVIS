"""Ações do Jarvis no computador.

executar(texto) devolve a frase que o Jarvis deve falar, ou None se o
texto não for um comando (aí quem responde é a IA). Só roda o que está
programado aqui: a IA nunca executa nada sozinha.
"""

import ctypes
import difflib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import webbrowser

from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import memoria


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


# TEXTO

def normalizar(texto):
    """Minúsculas, sem acento e sem pontuação (mantém o ponto de g1.com)."""
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"(?<=\w)\.(?=\w)", "\0", texto)
    texto = re.sub(r"[^\w\s\0]", " ", texto).replace("\0", ".")

    return " ".join(texto.split())


NUMEROS = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4,
    "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
    "quinze": 15, "vinte": 20, "trinta": 30, "quarenta": 40,
    "cinquenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80,
    "noventa": 90, "cem": 100,
}

NUMERO = r"(\d+|" + "|".join(NUMEROS) + r")"


def numero(texto):
    return int(texto) if texto.isdigit() else NUMEROS[texto]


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


threading.Thread(target=_carregar_programas, daemon=True).start()


def _achar_programa(nome):
    _programas_prontos.wait(timeout=10)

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


def _abrir(pedido):
    pedido = re.sub(r"\s+(?:pra|para) mim$|\s+por favor$|\s+ai$", "", pedido)
    aberto = _abrir_um(pedido)

    if aberto:
        return f"Abrindo {aberto}, senhor."

    # "abre o youtube e o spotify"
    partes = re.split(r"\s+e\s+(?:abre |abra )?", pedido)

    if len(partes) > 1:
        resultado = [(p, _abrir_um(p)) for p in partes]
        abertos = [a for _, a in resultado if a]
        faltou = [p for p, a in resultado if not a]

        if abertos:
            frase = f"Abrindo {' e '.join(abertos)}, senhor."

            if faltou:
                frase += f" Não encontrei {' nem '.join(faltou)}."

            return frase

    return f"Não encontrei {pedido}, senhor."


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


def _timer(comando):
    achou = re.search(r"\b" + DURACAO, comando)

    if not achou:
        return "De quanto tempo, senhor? Diga, por exemplo, timer de dez minutos."

    quantidade = numero(achou[1])
    unidade = achou[2]
    segundos = quantidade * UNIDADES[unidade]

    if achou[3]:
        segundos += UNIDADES[unidade] // 2

    if segundos <= 0:
        return "Esse tempo já acabou, senhor."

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
        assunto = " ".join(assunto.split())

    aviso = (
        f"Senhor, lembrete: {assunto}."
        if assunto else f"Senhor, o tempo de {duracao} acabou."
    )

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

    return (
        f"Certo, senhor. Aviso em {duracao}."
        if assunto else f"Timer de {duracao} iniciado, senhor."
    )


# COMANDOS

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
        "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]

EDUCACAO = re.compile(
    r"^(?:(?:por favor|entao|agora|ei|oi|ola|voce|pode|poderia|consegue|"
    r"quero que voce|preciso que voce|eu quero que voce)\s+)+"
)


def _volume(comando):
    if re.search(r"\b(?:mudo|muta|mutar|silencia|silenciar)\b", comando):
        _tecla(0xAD)
        return "Feito, senhor."

    if not re.search(r"\b(?:volume|som)\b", comando):
        return None

    nivel = re.search(r"\b" + NUMERO + r"\b", comando)

    if re.search(r"\b(?:aument\w*|sobe|suba|subir|mais alto)\b", comando):
        if not re.search(r"\bpara\b|\bpra\b", comando) or not nivel:
            _tecla(0xAF, 5)
            return "Volume aumentado, senhor."

    elif re.search(r"\b(?:abaix\w*|baix\w*|diminu\w*|reduz\w*)\b", comando):
        if not re.search(r"\bpara\b|\bpra\b", comando) or not nivel:
            _tecla(0xAE, 5)
            return "Volume reduzido, senhor."

    elif not re.match(r"(?:volume|som|coloca|coloque|bota|poe|deixa)\b", comando):
        return None

    if nivel:
        valor = min(numero(nivel[1]), 100)
        _tecla(0xAE, 50)            # zera (cada toque vale 2%)
        _tecla(0xAF, valor // 2)
        return f"Volume em {valor} por cento, senhor."

    return None


def executar(texto):
    comando = EDUCACAO.sub("", normalizar(texto))
    agora = datetime.now()

    if not comando:
        return None

    # Hora e data
    if re.search(r"\bque horas sao\b|\bqual a hora\b|\bme diz as horas\b", comando):
        return f"São {agora.hour} horas e {agora.minute} minutos, senhor."

    if re.search(r"\bque dia e hoje\b|\bqual a data\b|\bdata de hoje\b|"
                 r"\bque dia da semana\b", comando):
        return (f"Hoje é {DIAS[agora.weekday()]}, {agora.day} de "
                f"{MESES[agora.month - 1]} de {agora.year}, senhor.")

    # Memória: "lembra que eu gosto de café" (sem prazo) não é lembrete
    if re.match(r"(?:se )?lembr[ae](?: se)?(?: de)? que\b", comando) and not re.search(
        r"\b(?:em|daqui a|dentro de) " + DURACAO, comando
    ):
        fato = re.sub(r"^.*?\blembr[ae](?:[- ]se)?(?: de)?\s+que\s+", "", texto,
                      count=1, flags=re.I | re.S)
        memoria.guardar(fato)
        return "Vou me lembrar disso, senhor."

    if re.search(r"\bo que voce (?:lembra|sabe) (?:de|sobre) mim\b", comando):
        fatos = memoria.listar()

        if not fatos:
            return "Ainda não guardei nada sobre o senhor."

        return "Eu me lembro do seguinte. " + ". ".join(fatos) + "."

    if re.match(r"esquec[ae] tudo$", comando):
        memoria.apagar_tudo()
        return "Memória apagada, senhor."

    achou = re.match(r"(?:se )?esquec[ae](?: de)? que (.+)", comando)

    if achou:
        apagado = memoria.apagar(achou[1])
        return (f"Esqueci que {apagado}." if apagado
                else "Não encontrei isso na minha memória, senhor.")

    if re.match(r"(?:cancela|cancele|para|pare|apaga|apague)\s+(?:o |os |meu |meus )?"
                r"(?:timer|timers|temporizador|alarme|lembrete|lembretes)\b", comando):
        return _cancelar_timers()

    # Timer e lembrete
    if re.match(r"(?:me )?(?:lembr[ae]|avis[ae])(?: me)?\b", comando) or re.match(
        r"(?:(?:cria|crie|coloca|coloque|bota|inicia|inicie|marca|marque|faz|"
        r"faca|define|poe)\s+)?(?:um |o )?(?:timer|temporizador|alarme|cronometro)\b",
        comando
    ):
        return _timer(comando)

    # Anotações (usa o texto original, com acentos)
    if re.match(r"(?:anota|anote|anotar)\b", comando):
        nota = re.sub(r"^.*?\banot(?:ar|a|e)\b(?:\s+a[ií])?[\s,:]*(?:que\s+)?",
                      "", texto, count=1, flags=re.I | re.S).strip()

        if not nota:
            return "O que devo anotar, senhor?"

        with open(ANOTACOES, "a", encoding="utf-8") as arquivo:
            arquivo.write(f"[{agora:%d/%m/%Y %H:%M}] {nota}\n")

        return "Anotado, senhor."

    if re.match(r"(?:le|leia|ler|abre|abra|mostra)\s+(?:as |minhas |as minhas )?"
                r"(?:anotacoes|notas)$", comando):
        if not ANOTACOES.exists():
            return "O senhor ainda não tem anotações."

        os.startfile(ANOTACOES)
        return "Aqui estão suas anotações, senhor."

    # Previsão do tempo: a IA local não tem internet e inventaria
    if re.search(r"\bprevisao do tempo\b|\bvai chover\b|\bcomo (?:esta|ta) o tempo\b",
                 comando):
        _abrir_site("https://www.google.com/search?q=" + quote_plus(comando))
        return "Abri a previsão do tempo na tela, senhor."

    # Pesquisas
    achou = re.match(
        r"(?:pesquis[ae]r?|procur[ae]r?|busca|busque|buscar)\s+(.+)", comando
    )

    if achou:
        busca = achou[1]
        youtube = re.search(r"\b(?:no|do) youtube\b", busca)
        busca = re.sub(r"\b(?:no|do|na) (?:youtube|google|internet)\b", "", busca)
        busca = re.sub(r"^\s*(?:por|sobre)\s+", "", busca)
        busca = " ".join(busca.split())

        if busca:
            base = ("https://www.youtube.com/results?search_query="
                    if youtube else "https://www.google.com/search?q=")
            _abrir_site(base + quote_plus(busca))
            return f"Pesquisando {busca}, senhor."

    # Mídia
    if re.match(r"(?:pausa|pause|pausar|continua|continue|despausa)"
                r"(?: (?:a |o )?(?:musica|video))?$", comando):
        _tecla(0xB3)
        return "Feito, senhor."

    if re.match(r"(?:proxima|passa|pula)(?: (?:a |de )?(?:musica|faixa))?$", comando):
        _tecla(0xB0)
        return "Próxima, senhor."

    if re.match(r"(?:volta|musica|faixa)(?: (?:a )?(?:musica|faixa))? ?(?:anterior)?$",
                comando) and re.search(r"anterior|volta", comando):
        _tecla(0xB1)
        return "Voltando, senhor."

    achou = re.match(r"(?:toca|toque|tocar)\s+(.+)", comando)

    if achou:
        busca = re.sub(r"\s*\bno youtube\b", "", achou[1])
        _abrir_site("https://www.youtube.com/results?search_query="
                    + quote_plus(busca))
        return f"Abri a busca por {busca} no YouTube, senhor."

    # Volume
    resposta = _volume(comando)

    if resposta:
        return resposta

    if re.match(r"(?:bloqueia|bloqueie|bloquear|tranca)\s+(?:a |o )?"
                r"(?:tela|computador|pc)$", comando):
        ctypes.windll.user32.LockWorkStation()
        return "Tela bloqueada, senhor."

    # Abrir programas, sites e pastas
    achou = re.match(
        r"(?:me )?(?:abre|abra|abrir|abri|inicia|inicie|iniciar|executa|execute|"
        r"entra n[oa]|entre n[oa])\s+(.+)", comando
    )

    if achou:
        return _abrir(achou[1])

    # Ações que ele ainda não faz: melhor avisar do que a IA fingir que fez
    if re.match(r"(?:fecha|feche|fechar|desliga|desligue|reinicia|reinicie|"
                r"apaga|apague|deleta|delete|exclui|instala|instale|envia|envie|"
                r"liga|ligue)\s", comando):
        return "Isso eu ainda não sei fazer, senhor."

    return None


if __name__ == "__main__":
    print("Digite um comando (ENTER vazio para sair).")

    while texto := input("\n> ").strip():
        print(executar(texto) or "[não é comando: iria para a IA]")
