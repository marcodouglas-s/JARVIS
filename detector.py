"""Detector de "Hey, Jarvis": ouve só o nome, sem transcrever ninguém.

Usa os modelos do openWakeWord (github.com/dscripka/openWakeWord), que rodam
neste PC gastando cerca de 1% de um núcleo. Os modelos têm licença
CC BY-NC-SA 4.0: uso pessoal, não comercial.
"""

import numpy as np

from config import PASTA

PASSO = 1280                  # 80 ms, o ritmo em que os modelos foram treinados
CERTEZA = 0.4                 # daqui para cima, é o nome
DUVIDA = 0.015                # entre os dois, vale conferir (conversa comum dá 0)


class Detector:

    def __init__(self):
        import onnxruntime

        opcoes = onnxruntime.SessionOptions()
        opcoes.intra_op_num_threads = 1
        opcoes.log_severity_level = 3
        self._som, self._voz, self._nome = [
            onnxruntime.InferenceSession(str(PASTA / "modelos" / arquivo), opcoes)
            for arquivo in ("melspectrogram.onnx", "embedding_model.onnx",
                            "hey_jarvis_v0.1.onnx")
        ]
        self._quantos = self._nome.get_inputs()[0].shape[1]
        self.zerar()

    def zerar(self):
        self._sobra = np.zeros(0, dtype=np.float32)
        self._antes = np.zeros(480, dtype=np.float32)
        self._quadros = np.ones((76, 32), dtype=np.float32)
        self._tracos = np.zeros((self._quantos, 96), dtype=np.float32)
        self._vistos = 0

    @staticmethod
    def _rodar(modelo, entrada):
        return modelo.run(None, {modelo.get_inputs()[0].name: entrada})[0]

    def ouvir(self, bloco):
        """Recebe som em 16 kHz. Devolve a certeza de ter ouvido o nome, de 0 a 1."""
        self._sobra = np.concatenate([self._sobra, bloco])
        certeza = 0.0

        while len(self._sobra) >= PASSO:
            novo, self._sobra = self._sobra[:PASSO], self._sobra[PASSO:]
            som = np.concatenate([self._antes, np.clip(novo, -1, 1) * 32767])
            self._antes = som[-480:]
            quadros = self._rodar(self._som, som[None].astype(np.float32))
            quadros = quadros.reshape(-1, 32) / 10 + 2
            self._quadros = np.vstack([self._quadros, quadros])[-76:]
            traco = self._rodar(
                self._voz, self._quadros[None, :, :, None].astype(np.float32))
            self._tracos = np.vstack([self._tracos[1:], traco.reshape(1, 96)])
            self._vistos += 1

            if self._vistos > 5:
                certeza = max(certeza, self._rodar(
                    self._nome, self._tracos[None].astype(np.float32)).item())

        return certeza
