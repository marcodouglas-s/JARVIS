"""Microfone e alto-falante.

O microfone fica aberto o tempo todo e entrega blocos de 50 ms, em 16 kHz. O áudio só
existe na memória, por poucos segundos, e nunca é gravado em arquivo.
"""

import queue
import threading
import time

from collections import deque

import numpy as np
import sounddevice as sd

from eco import TAXA, Reamostrador, Referencia

DURACAO_BLOCO = 0.05
MAXIMO_NA_FILA = 400          # 20 segundos: depois disso descarta o mais antigo


class SemMicrofone(Exception):
    """O microfone sumiu ou parou de mandar som."""


class Microfone:

    def __init__(self, dispositivo=None):
        self.dispositivo = dispositivo
        self._fila = queue.Queue(MAXIMO_NA_FILA)
        self._entrada = None
        self._reamostrador = None
        self.total = 0                # amostras em 16 kHz desde que foi ligado

    @property
    def ligado(self):
        return self._entrada is not None

    def ligar(self):
        if self._entrada:
            return

        self.limpar()

        try:
            dados = sd.query_devices(self.dispositivo, "input")
            taxa = int(dados["default_samplerate"])
            self._reamostrador = Reamostrador(taxa)
            self.total = 0
            entrada = sd.InputStream(
                device=self.dispositivo,
                samplerate=taxa,
                channels=1,
                dtype="float32",
                blocksize=int(taxa * DURACAO_BLOCO),
                callback=self._receber
            )
            entrada.start()

        except Exception as erro:
            raise SemMicrofone(f"não consegui abrir o microfone ({erro})") from erro

        self._entrada = entrada

    def _receber(self, dados, quadros, tempo, situacao):
        self.total += int(TAXA * DURACAO_BLOCO)
        item = (dados[:, 0].copy(), time.perf_counter(), self.total)

        while True:
            try:
                self._fila.put_nowait(item)
                return

            except queue.Full:
                try:
                    self._fila.get_nowait()
                except queue.Empty:
                    pass

    def ler(self):
        """Próximo bloco: (áudio, volume, momento em que terminou, posição)."""
        try:
            bloco, momento, posicao = self._fila.get(timeout=2)

        except queue.Empty:
            raise SemMicrofone("o microfone parou de responder") from None

        bloco = self._reamostrador.processar(bloco)
        tamanho = int(TAXA * DURACAO_BLOCO)

        if len(bloco) != tamanho:           # taxa incomum: completa ou apara
            bloco = np.resize(bloco, tamanho)

        return bloco, float(np.sqrt(np.mean(bloco ** 2))), momento, posicao

    def limpar(self):
        while True:
            try:
                self._fila.get_nowait()
            except queue.Empty:
                return

    def desligar(self):
        """Solta o microfone de verdade: o Windows mostra que ele não está em uso."""
        entrada, self._entrada = self._entrada, None

        if entrada:
            try:
                entrada.close()
            except Exception:
                pass

        self.limpar()


class AltoFalante:
    """Toca os trechos em ordem e pode parar em centésimos de segundo."""

    def __init__(self, taxa):
        self.taxa = taxa
        self.nivel = 0.0              # volume que está saindo agora
        self._trechos = deque()   # [áudio, posição, ao_comecar, ao_terminar, cancelado]
        self._trava = threading.Lock()
        self._abrindo = threading.Lock()
        self._saida = None
        self._pausado = False
        self._ganho = 1.0
        self._niveis = deque([0.0], maxlen=40)
        self._avisos = queue.Queue()
        self._tocados = deque(maxlen=200)      # blocos que saíram, para o eco
        self._reamostrador = None
        self._abertura = 0                     # muda a cada vez que o som abre
        self._posicao = (0, 0.0)               # amostras e momento da última
        self.referencia = Referencia()
        self.parado_desde = time.monotonic()
        threading.Thread(target=self._avisar, daemon=True).start()

    # Os avisos saem por outra thread: a do áudio não pode esperar
    def _avisar(self):
        while True:
            funcao, *dados = self._avisos.get()

            try:
                funcao(*dados)
            except Exception as erro:
                print(f"Erro ao avisar sobre a voz: {erro}")

    @property
    def aberta(self):
        return self._saida is not None

    def abrir(self):
        # Trava própria: a thread do áudio usa a outra e não pode ficar presa
        # enquanto o Windows abre o aparelho
        with self._abrindo:
            if self._saida:
                return

            saida = sd.OutputStream(
                samplerate=self.taxa, channels=1, dtype="float32",
                blocksize=int(self.taxa * 0.02), latency=0.08,
                callback=self._tocar
            )
            self._reamostrador = Reamostrador(self.taxa)
            self._tocados.clear()
            self.referencia = Referencia()
            self._abertura += 1
            self._contador = 0
            saida.start()
            self._saida = saida

    def fechar(self):
        with self._abrindo:
            saida, self._saida = self._saida, None

        if saida:
            try:
                saida.close()
            except Exception:
                pass

    def _tocar(self, saida, quadros, tempo, situacao):
        saida.fill(0)
        alvo = 0.0 if self._pausado else 1.0

        with self._trava:
            feito = 0
            parado = self._pausado and self._ganho == 0.0

            while not parado and feito < quadros and self._trechos:
                trecho = self._trechos[0]
                audio, posicao, ao_comecar, _, cancelado = trecho

                if cancelado.is_set():
                    self._trechos.popleft()
                    self._avisos.put((trecho[3],))
                    continue

                if ao_comecar:
                    atraso = getattr(tempo, "outputBufferDacTime", 0) - getattr(
                        tempo, "currentTime", 0)
                    atraso = atraso if 0 < atraso < 1 else 0.0
                    self._avisos.put((ao_comecar, time.perf_counter() + atraso))
                    trecho[2] = None

                parte = audio[posicao:posicao + quadros - feito]
                saida[feito:feito + len(parte), 0] = parte
                feito += len(parte)
                trecho[1] += len(parte)

                if trecho[1] >= len(audio):
                    self._trechos.popleft()
                    self._avisos.put((trecho[3],))

            if self._ganho != alvo:
                # Rampa curta: pausar e continuar sem estalo
                saida[:, 0] *= np.linspace(self._ganho, alvo, quadros)
                self._ganho = alvo

            if feito:
                self.parado_desde = time.monotonic()

        self._registrar(float(np.sqrt(np.mean(saida ** 2))))
        self._tocados.append((self._contador, saida[:, 0].copy()))
        self._contador += TAXA // 50
        self._posicao = (self._contador, time.perf_counter())

    def _registrar(self, nivel):
        self.nivel = nivel
        self._niveis.append(nivel)

    def tocado(self):
        """(abertura, posição, momento, referência) para o cancelador de eco."""
        while self._tocados:
            inicio, bloco = self._tocados.popleft()
            self.referencia.acrescentar(
                inicio, self._reamostrador.processar(bloco)
            )

        return (self._abertura, *self._posicao, self.referencia)

    def nivel_recente(self):
        """Maior volume dos últimos 0,8 s: é o eco que pode estar no ar."""
        return max(self._niveis)

    def tocar(self, audio, ao_comecar, ao_terminar, cancelado=None):
        with self._trava:
            self._trechos.append([
                audio, 0, ao_comecar, ao_terminar, cancelado or threading.Event()
            ])

    def segundos_na_fila(self):
        with self._trava:
            return sum(len(t[0]) - t[1] for t in self._trechos) / self.taxa

    def pausar(self):
        self._pausado = True

    def continuar(self):
        self._pausado = False

    def cancelar(self):
        """Joga fora tudo o que ainda não tocou."""
        with self._trava:
            restantes = list(self._trechos)
            self._trechos.clear()

        for trecho in restantes:
            self._avisos.put((trecho[3],))

        self._pausado = False
        self.nivel = 0.0


def procurar_de_novo():
    """Refaz a lista de aparelhos de som (fone conectado depois, por exemplo).

    Feche o microfone e o alto-falante antes.
    """
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass
