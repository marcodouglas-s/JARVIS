"""Sala virtual para testar o Jarvis sem microfone nem alto-falante.

O som é de verdade: a fala do "usuário" é gerada pelo Piper, a voz do Jarvis
volta para o microfone como eco e o detector de voz é o mesmo do programa. São
de mentira só o reconhecimento das palavras (devolve o que foi dito) e os
servidores do Groq e do Ollama.
"""

import http.server
import json
import os
import re
import sys
import tempfile
import threading
import time
import types

from pathlib import Path

import numpy as np

PASTA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PASTA))

TAXA = 48000


class Sala:
    """Linha do tempo do que se ouve e do que toca."""

    def __init__(self, minutos=12):
        self.fala = np.zeros(TAXA * 60 * minutos, dtype=np.float32)
        self.tocado = np.zeros_like(self.fala)
        self.inicio = time.perf_counter()
        self.eco = 0.3
        self.ruido = 0.0008
        self.conectado = True
        self.ditas = []                       # (início, fim, texto)
        self._sorteio = np.random.default_rng(1)

    def agora(self):
        return time.perf_counter() - self.inicio

    def dizer(self, texto, audio):
        i = round((self.agora() + 0.05) * TAXA)
        self.fala[i:i + len(audio)] += audio
        fim = (i + len(audio)) / TAXA
        self.ditas.append((i / TAXA, fim, texto))

        return fim

    def captar(self, inicio, quantas):
        atraso = round(0.12 * TAXA)
        som = self.fala[inicio:inicio + quantas] + self.ruido * (
            self._sorteio.standard_normal(quantas).astype(np.float32))
        a = inicio - atraso

        if a > 1000:
            som = som + self.eco * (
                self.tocado[a:a + quantas] + 0.4 * self.tocado[a - 600:a - 600 + quantas])

        return som

    def dito_ate_agora(self):
        """O que o Whisper responderia: a última fala, até onde ela chegou."""
        if not self.ditas:
            return ""

        inicio, fim, texto = self.ditas[-1]
        palavras = texto.split()
        parte = min(1.0, (self.agora() - inicio + 0.15) / (fim - inicio))

        return " ".join(palavras[:max(1, round(len(palavras) * parte))])


class _Fluxo:

    def __init__(self, sala, samplerate, blocksize, callback):
        self.sala, self.taxa, self.bloco = sala, samplerate, blocksize
        self.callback, self.vivo = callback, False

    def start(self):
        self.vivo = True
        threading.Thread(target=self._rodar, daemon=True).start()

    def close(self):
        self.vivo = False

    def _rodar(self):
        from scipy.signal import resample_poly

        posicao = round(self.sala.agora() * TAXA)
        passo = round(self.bloco * TAXA / self.taxa)
        antes = np.zeros(2 * self.bloco, dtype=np.float32)

        while self.vivo:
            espera = (posicao + passo) / TAXA - self.sala.agora()

            if espera > 0:
                time.sleep(espera)

            if self.entrada:
                if self.sala.conectado:
                    som = self.sala.captar(posicao, passo)
                    self.callback(som.reshape(-1, 1), passo, None, None)
            else:
                saida = np.zeros((self.bloco, 1), dtype=np.float32)
                self.callback(saida, self.bloco, types.SimpleNamespace(), None)
                junto = np.concatenate([antes, saida[:, 0]])
                antes = junto[-2 * self.bloco:]
                som = resample_poly(junto, passo, self.bloco)
                i = posicao + round(0.08 * TAXA)
                meio = passo + passo // 2
                self.sala.tocado[i:i + passo] = som[meio:meio + passo]

            posicao += passo


def instalar_som(sala):
    """Troca o sounddevice e o Whisper pelos de teste."""

    class Entrada(_Fluxo):
        entrada = True

        def __init__(self, device=None, samplerate=0, channels=1, dtype="",
                     blocksize=0, callback=None):
            super().__init__(sala, samplerate, blocksize, callback)

    class Saida(_Fluxo):
        entrada = False

        def __init__(self, samplerate=0, channels=1, dtype="", blocksize=0,
                     latency=0, callback=None):
            super().__init__(sala, samplerate, blocksize, callback)

    def aparelho(dispositivo=None, tipo=None):
        if not sala.conectado:
            raise OSError("nenhum aparelho")
        return {"default_samplerate": TAXA}

    sys.modules["sounddevice"] = types.SimpleNamespace(
        InputStream=Entrada, OutputStream=Saida, query_devices=aparelho,
        _terminate=lambda: None, _initialize=lambda: None
    )

    import faster_whisper

    from faster_whisper.vad import get_speech_timestamps

    class Whisper:
        chamadas = 0

        def __init__(self, *dados, **opcoes):
            pass

        def transcribe(self, audio, vad_filter=False, **opcoes):
            Whisper.chamadas += 1
            tem_voz = bool(get_speech_timestamps(audio))
            time.sleep(0.15)
            texto = sala.dito_ate_agora() if tem_voz else ""

            return iter([types.SimpleNamespace(text=texto)]), None

    faster_whisper.WhisperModel = Whisper

    return Whisper


class Servidor:
    """Groq e Ollama de mentira, que guardam o que receberam."""

    def __init__(self, sala):
        self.sala = sala
        self.resposta = "Entendido, senhor."
        self.recebidos = {"voz": 0, "groq": [], "ollama": []}
        self.groq_ligado = True
        servidor = self

        class Pagina(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *dados):
                pass

            def do_POST(self):
                servidor._atender(self)

        self._http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
        self._http.daemon_threads = True
        threading.Thread(target=self._http.serve_forever, daemon=True).start()
        self.endereco = f"http://127.0.0.1:{self._http.server_port}"

    def _atender(self, pedido):
        corpo = pedido.rfile.read(int(pedido.headers["Content-Length"]))
        do_pc = "ollama" in pedido.path

        if not do_pc and not self.groq_ligado:
            pedido.close_connection = True
            return

        if "transcriptions" in pedido.path:
            self.recebidos["voz"] += 1
            time.sleep(0.1)
            texto = self.sala.ditas[-1][2] if self.sala.ditas else ""
            resposta = json.dumps({"text": texto}).encode()
            pedido.send_response(200)
            pedido.send_header("Content-Length", str(len(resposta)))
            pedido.end_headers()
            pedido.wfile.write(resposta)
            return

        self.recebidos["ollama" if do_pc else "groq"].append(json.loads(corpo))
        pedido.send_response(200)
        pedido.send_header("Transfer-Encoding", "chunked")
        pedido.end_headers()

        def enviar(texto):
            dados = texto.encode()
            pedido.wfile.write(b"%x\r\n%s\r\n" % (len(dados), dados))
            pedido.wfile.flush()

        try:
            for palavra in re.findall(r"\S+\s*", self.resposta):
                enviar(
                    json.dumps({"message": {"content": palavra}}) + "\n" if do_pc else
                    "data: " + json.dumps(
                        {"choices": [{"delta": {"content": palavra}}]}) + "\n\n"
                )
                time.sleep(0.01)

            if not do_pc:
                enviar("data: [DONE]\n\n")

            pedido.wfile.write(b"0\r\n\r\n")
            pedido.wfile.flush()

        except OSError:
            pass                              # o Jarvis cancelou


def isolar():
    """Nenhum teste toca nos seus arquivos: tudo vai para uma pasta provisória."""
    pasta = Path(tempfile.mkdtemp(prefix="jarvis_teste_"))

    import config

    config.ARQUIVO_AJUSTES = pasta / "ajustes.json"
    config.ajustes.clear()
    config.ajustes.update(json.loads(json.dumps(config.PADRAO)))

    import automacao
    import desempenho
    import memoria
    import registro

    memoria.ARQUIVO = pasta / "memoria.json"
    automacao.ANOTACOES = pasta / "anotacoes.txt"
    desempenho.ARQUIVO = pasta / "desempenho.csv"
    registro.ARQUIVO = pasta / "erros.txt"
    automacao._programas_prontos.set()

    return pasta


def tem_voz_instalada():
    return (PASTA / "pt_BR-faber-medium.onnx").exists()


os.environ["NO_PROXY"] = "127.0.0.1"
