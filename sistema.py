"""Uso de processador e memória, do computador e do próprio Jarvis."""

import os

try:
    import psutil
except ImportError:      # instalação antiga: rode instalar.bat
    psutil = None

if psutil:
    _processo = psutil.Process(os.getpid())
    # A primeira leitura de CPU sempre dá zero: serve só de ponto de partida
    psutil.cpu_percent(None)
    _processo.cpu_percent(None)


def uso_do_computador():
    """(CPU em %, RAM em %, RAM usada em GB, RAM total em GB) ou None."""
    if not psutil:
        return None

    memoria = psutil.virtual_memory()

    return (psutil.cpu_percent(0.2), memoria.percent,
            (memoria.total - memoria.available) / 1024 ** 3,
            memoria.total / 1024 ** 3)


def uso_do_jarvis():
    """(CPU em % do computador, RAM em MB) desde a última chamada."""
    if not psutil:
        return None, None

    return (_processo.cpu_percent(None) / (os.cpu_count() or 1),
            _processo.memory_info().rss / 1024 ** 2)


def nucleos():
    return (psutil.cpu_count(logical=False) if psutil else None) or os.cpu_count()
