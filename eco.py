"""Cancelador de eco: tira do microfone a voz do próprio Jarvis.

O programa sabe exatamente o que está tocando. Um filtro adaptativo aprende
como esse som chega ao microfone (atraso, volume, reflexos da sala) e o
subtrai. O que sobra é a sua voz.

Só com NumPy, e custa cerca de 1% de um núcleo do processador.
"""

import numpy as np

from scipy.signal import resample_poly

TAXA = 16000


class Reamostrador:
    """Converte blocos seguidos para 16 kHz sem emendas, com 10 ms de atraso."""

    def __init__(self, taxa):
        divisor = np.gcd(taxa, TAXA)
        self.sobe, self.desce = TAXA // divisor, taxa // divisor
        self.igual = taxa == TAXA
        self._antes = np.zeros(taxa // 50, dtype=np.float32)

    def processar(self, bloco):
        if self.igual:
            return bloco

        junto = np.concatenate([self._antes, bloco])
        self._antes = junto[-len(self._antes):]
        novo = resample_poly(junto, self.sobe, self.desce)
        tamanho = len(bloco) * self.sobe // self.desce

        return novo[TAXA // 100:TAXA // 100 + tamanho].astype(np.float32)


class Referencia:
    """O que já saiu pelo alto-falante, em 16 kHz, por posição."""

    def __init__(self, segundos=4):
        self._som = np.zeros(TAXA * segundos, dtype=np.float32)
        self.total = 0

    def acrescentar(self, inicio, bloco):
        self.total = inicio          # pode haver um salto, se ninguém leu a tempo
        posicoes = np.arange(self.total, self.total + len(bloco)) % len(self._som)
        self._som[posicoes] = bloco
        self.total += len(bloco)

    def trecho(self, inicio, tamanho):
        posicoes = np.arange(inicio, inicio + tamanho)
        valido = (posicoes >= max(0, self.total - len(self._som))) & (
            posicoes < self.total)

        return np.where(valido, self._som[posicoes % len(self._som)], 0)


class Cancelador:
    """Filtro de Kalman no domínio da frequência (Enzner e Vary, 2006).

    Aprende rápido quando só o Jarvis fala e, sozinho, quase para de aprender
    quando alguém fala por cima.
    """

    N = 400                                  # 25 ms por passo
    PARTES = 18                              # alcança 450 ms de atraso
    MEMORIA = 0.999                          # o quanto a sala costuma mudar

    def __init__(self):
        self.zerar()

    def zerar(self):
        forma = (self.PARTES, self.N + 1)
        self._filtro = np.zeros(forma, dtype=complex)
        self._incerteza = np.full(forma, 0.1)
        self._espectros = np.zeros(forma, dtype=complex)
        self._antes = np.zeros(self.N)
        self._resto = np.zeros(self.N + 1)
        self._pior = 0

    def _avancar(self, tocado):
        self._espectros = np.roll(self._espectros, 1, axis=0)
        self._espectros[0] = np.fft.rfft(np.concatenate([self._antes, tocado]))
        self._antes = tocado

    def relembrar(self, tocado):
        """Depois de um salto na escuta: repõe o que tocou por último."""
        for i in range(0, len(tocado), self.N):
            self._avancar(tocado[i:i + self.N])

    def _passo(self, microfone, tocado):
        n = self.N
        self._avancar(tocado)
        x = self._espectros

        eco = np.fft.irfft((self._filtro * x).sum(axis=0))[n:]
        resto = microfone - eco
        potencia = np.abs(x) ** 2

        if potencia.sum() > 1e-3:
            erro = np.fft.rfft(np.concatenate([np.zeros(n), resto]))
            self._resto = 0.6 * self._resto + 0.4 * np.abs(erro) ** 2
            total = 0.5 * (self._incerteza * potencia).sum(axis=0)
            ganho = self._incerteza / (total + self._resto + 1e-9)

            passo = np.fft.irfft(ganho * np.conj(x) * erro, axis=1)
            passo[:, n:] = 0                 # só ecos que chegam depois do som
            self._filtro = self.MEMORIA * (self._filtro + np.fft.rfft(passo, axis=1))
            self._incerteza = (
                self.MEMORIA ** 2
                * np.clip(1 - 0.5 * ganho * potencia, 0, 1) * self._incerteza
                + (1 - self.MEMORIA ** 2) * np.abs(self._filtro) ** 2 + 1e-9
            )

        # Se o resultado piora o som por 1 s, o filtro se perdeu: recomeça
        antes, depois = np.dot(microfone, microfone), np.dot(resto, resto)
        self._pior = self._pior + 1 if depois > 1.5 * antes + 1e-6 else 0

        if self._pior >= 40:
            self.zerar()

        return resto if depois < antes else microfone

    def limpar(self, microfone, tocado):
        """Blocos de 16 kHz com tamanho múltiplo de N."""
        return np.concatenate([
            self._passo(microfone[i:i + self.N], tocado[i:i + self.N])
            for i in range(0, len(microfone), self.N)
        ]).astype(np.float32)
