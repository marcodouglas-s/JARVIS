"""Medição de cada resposta, gravada em desempenho.csv.

Guarda só tempos e uso do computador. Nunca o que foi dito.
"""

import csv
import statistics
import threading
import time

import sistema

from config import PASTA

ARQUIVO = PASTA / "desempenho.csv"
TAMANHO_MAXIMO = 1_000_000

# nome: (explicação, momento inicial, momento final)
ETAPAS = {
    "captura": ("duração da sua fala", "comecou", "parou"),
    "fim_da_fala": ("perceber que você parou", "parou", "percebeu"),
    "transcricao": ("ter o texto pronto, depois da pausa", "parou", "texto"),
    "primeiro_token": ("primeira palavra da IA", "texto", "token"),
    "primeira_frase": ("primeiro trecho pronto para falar", "texto", "frase"),
    "sintese": ("gerar a voz do primeiro trecho", "frase", "voz"),
    "primeiro_audio": ("TOTAL: de você parar até ele falar", "parou", "audio"),
    "interacao": ("de você parar até ele terminar", "parou", "fim"),
}

COLUNAS = ["data", "tipo", "modo", *ETAPAS, "cpu_jarvis", "ram_jarvis_mb"]

_trava = threading.Lock()


class Medicao:
    """Momentos de uma interação. Cada um é marcado uma vez só."""

    def __init__(self, **momentos):
        self.momentos = dict(momentos)
        self.tipo = "ia"
        self.modo = "local"
        sistema.uso_do_jarvis()

    def marcar(self, nome, momento=None):
        self.momentos.setdefault(nome, momento or time.perf_counter())

    def etapa(self, nome):
        _, inicio, fim = ETAPAS[nome]

        if inicio in self.momentos and fim in self.momentos:
            return max(0.0, self.momentos[fim] - self.momentos[inicio])

        return None

    def salvar(self):
        cpu, ram = sistema.uso_do_jarvis()
        linha = {
            "data": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tipo": self.tipo, "modo": self.modo,
            "cpu_jarvis": "" if cpu is None else round(cpu, 1),
            "ram_jarvis_mb": "" if ram is None else round(ram),
        }

        for nome in ETAPAS:
            valor = self.etapa(nome)
            linha[nome] = "" if valor is None else round(valor, 3)

        try:
            with _trava:
                novo = not ARQUIVO.exists()

                if not novo and ARQUIVO.stat().st_size > TAMANHO_MAXIMO:
                    ARQUIVO.replace(ARQUIVO.with_name("desempenho.anterior.csv"))
                    novo = True

                with open(ARQUIVO, "a", newline="", encoding="utf-8") as arquivo:
                    escritor = csv.DictWriter(arquivo, COLUNAS)

                    if novo:
                        escritor.writeheader()

                    escritor.writerow(linha)

        except OSError:
            pass

    def resumo(self):
        partes = [
            f"{rotulo} {valor:.2f}s"
            for rotulo, nome in (
                ("fala entendida", "transcricao"), ("IA", "primeiro_token"),
                ("1ª frase", "primeira_frase"), ("voz", "sintese"),
                ("TOTAL até falar", "primeiro_audio"))
            if (valor := self.etapa(nome)) is not None
        ]

        return " | ".join(partes)


def medianas(ultimas=200):
    """{(tipo, modo): (quantidade, {etapa: mediana})} do uso real."""
    if not ARQUIVO.exists():
        return {}

    with open(ARQUIVO, newline="", encoding="utf-8") as arquivo:
        linhas = list(csv.DictReader(arquivo))[-ultimas:]

    grupos = {}

    for linha in linhas:
        grupos.setdefault((linha["tipo"], linha["modo"]), []).append(linha)

    return {
        chave: (len(grupo), {
            nome: statistics.median(valores)
            for nome in ETAPAS
            if (valores := [float(l[nome]) for l in grupo if l.get(nome)])
        })
        for chave, grupo in grupos.items()
    }
