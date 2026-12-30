"""Painel visual: uma janela que mostra o que o Jarvis está fazendo.

Roda só neste computador (127.0.0.1) e não precisa de internet.
"""

import json
import os
import subprocess
import threading
import urllib.request
import webbrowser

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORTA = 8765
ENDERECO = f"http://127.0.0.1:{PORTA}/"
PAGINA = Path(__file__).resolve().parent / "painel.html"
MAXIMO_PEDIDO = 20_000

# iniciando, espera, ouvindo, interpretando, pensando, executando, falando,
# mudo, erro, desligado
_estado = {
    "estado": "iniciando",
    "chamado": "Jarvis",     # o que dizer para ativar
    "aviso": "",             # explicação curta quando há um erro
    "voce": "",
    "jarvis": "",
    "cerebro": "",
    "microfone": True,
    "timers": [],
    "tempo": None,           # segundos entre você parar de falar e ele responder
    "nivel": 0,              # volume real do microfone ou da voz
}
_versoes = dict.fromkeys(_estado, 1)
_versao = 1
_mudou = threading.Condition()
_janelas = 0
_ligado = False
_servidor = None
_acoes = {}

# Resultados de iniciar()
LIGADO, JA_ABERTO, SEM_PAINEL = "ligado", "ja aberto", "sem painel"


def configurar(acoes):
    """acoes: nome -> função que recebe os dados e devolve a resposta."""
    _acoes.update(acoes)


def publicar(**campos):
    """Atualiza o painel. Só o que mudou é enviado."""
    global _versao

    with _mudou:
        novos = {c: v for c, v in campos.items() if _estado.get(c) != v}

        if not novos:
            return

        _versao += 1
        _estado.update(novos)
        _versoes.update(dict.fromkeys(novos, _versao))
        _mudou.notify_all()


class _Pagina(BaseHTTPRequestHandler):

    def log_message(self, *args):
        pass

    def _responder(self, codigo, tipo, corpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        # Recusa sites que tentem ler o painel por outro endereço
        if self.headers.get("Host") != f"127.0.0.1:{PORTA}":
            self.send_error(403)

        elif self.path == "/":
            self._responder(200, "text/html; charset=utf-8", PAGINA.read_bytes())

        elif self.path == "/quem":
            self._responder(200, "text/plain", b"jarvis")

        elif self.path == "/eventos":
            self._transmitir()

        else:
            self.send_error(404)

    def do_POST(self):
        # O cabeçalho próprio impede que outro site mande ordens ao Jarvis
        if (self.headers.get("Host") != f"127.0.0.1:{PORTA}"
                or self.headers.get("X-Jarvis") != "painel"
                or self.path != "/acao"):
            self.send_error(403)
            return

        try:
            tamanho = int(self.headers.get("Content-Length", 0))

            if tamanho > MAXIMO_PEDIDO:
                raise ValueError("pedido grande demais")

            pedido = json.loads(self.rfile.read(tamanho))
            resposta = _acoes[pedido.pop("acao")](**pedido)
            codigo, corpo = 200, {"ok": True, "dados": resposta}

        except Exception as erro:
            codigo, corpo = 400, {"ok": False, "erro": str(erro)}

        self._responder(codigo, "application/json; charset=utf-8",
                        json.dumps(corpo, ensure_ascii=False).encode("utf-8"))

    def _transmitir(self):
        global _janelas

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        with _mudou:
            _janelas += 1

        vista = 0

        try:
            self.wfile.write(b"retry: 700\n\n")

            while True:
                with _mudou:
                    _mudou.wait_for(lambda: _versao > vista, timeout=10)
                    novos = {c: v for c, v in _estado.items() if _versoes[c] > vista}
                    vista = _versao

                self.wfile.write(
                    f"data: {json.dumps(novos, ensure_ascii=False)}\n\n".encode("utf-8")
                )
                self.wfile.flush()

        except OSError:
            pass   # a janela foi fechada

        finally:
            with _mudou:
                _janelas -= 1


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"   # no Windows, evita dois na mesma porta


def abrir():
    """Abre a janela do painel. Devolve False se ele não estiver ligado."""

    if _ligado:
        mostrar_janela()

    return _ligado


def mostrar_janela():
    pastas = [os.environ.get(p, "") for p in
              ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]

    for navegador in (r"Microsoft\Edge\Application\msedge.exe",
                      r"Google\Chrome\Application\chrome.exe"):
        for pasta in filter(None, pastas):
            caminho = Path(pasta) / navegador

            if caminho.exists():
                subprocess.Popen([
                    str(caminho), f"--app={ENDERECO}", "--window-size=980,720"
                ])
                return

    webbrowser.open(ENDERECO)


def _abrir_se_preciso():
    # Se o painel de antes ficou aberto, ele se reconecta sozinho
    if _janelas == 0:
        abrir()


def _outro_jarvis():
    try:
        abrir_url = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

        with abrir_url(ENDERECO + "quem", timeout=2) as resposta:
            return resposta.read() == b"jarvis"

    except OSError:
        return False


def iniciar(janela=True):
    """Liga o painel e diz se já existe outro Jarvis aberto."""
    global _ligado, _servidor

    if _ligado:
        return LIGADO

    try:
        _servidor = _Servidor(("127.0.0.1", PORTA), _Pagina)

    except OSError:
        if _outro_jarvis():
            return JA_ABERTO

        print("Painel desligado: outro programa está usando a porta dele.")
        return SEM_PAINEL

    _ligado = True
    threading.Thread(target=_servidor.serve_forever, daemon=True).start()

    if janela:
        espera = threading.Timer(1.5, _abrir_se_preciso)
        espera.daemon = True
        espera.start()

    return LIGADO
