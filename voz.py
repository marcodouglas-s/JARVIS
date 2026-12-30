"""A voz do Jarvis: gera, trata e toca, tudo na memória.

Uma thread prepara o próximo trecho enquanto o atual ainda está tocando.
"""

import itertools
import queue
import threading
import time

from collections import OrderedDict

import numpy as np

import efeitos

from audio import AltoFalante
from config import PASTA, ajustes, perfil_de_voz
from registro import registrar_erro
from texto import limpar_para_fala

MAXIMO_ADIANTADO = 15         # segundos de voz prontos na frente, no máximo
MAXIMO_NO_CACHE = 80
LETRAS_NO_CACHE = 70          # só frases curtas, que se repetem

_numeros = itertools.count(1)


class Turno:
    """Uma resposta. Cancelar o turno descarta tudo o que é dela."""

    def __init__(self, medicao=None):
        self.numero = next(_numeros)
        self.cancelado = threading.Event()
        self.medicao = medicao
        self.falado = []           # trechos que chegaram a tocar


_voz = None
_modelo = None
_carregar = threading.RLock()
_gerar = threading.Lock()
_cache = OrderedDict()
_textos = queue.Queue(64)
_pendentes = 0
_mudou = threading.Condition()
_saida = None
_atual = None                  # (turno, texto) que está tocando


def _ao_falar(texto):
    pass


def configurar(ao_falar):
    """ao_falar recebe cada trecho no momento em que ele começa a tocar."""
    global _ao_falar
    _ao_falar = ao_falar


# GERAR

def carregar():
    """Carrega o Piper uma vez só (ou de novo, se a voz mudar nos ajustes)."""
    global _voz, _modelo, _saida

    nome = ajustes["voz"]["modelo"]

    with _carregar:
        if _modelo == nome:
            return _voz

        from piper_tts import PiperVoice

        arquivo = PASTA / f"{nome}.onnx"

        if not arquivo.exists():
            raise FileNotFoundError(
                f"Falta a voz {nome}. Rode o instalar.bat para baixar."
            )

        voz = PiperVoice.load(str(arquivo))
        taxa = voz.config.sample_rate

        if _saida is None or _saida.taxa != taxa:
            if _saida:
                _saida.fechar()
            _saida = AltoFalante(taxa)

        _voz, _modelo = voz, nome

        return voz


def gerar(texto, perfil=None):
    """Áudio pronto de um texto, ou None se não houver o que falar."""
    from piper_tts.config import SynthesisConfig

    texto = limpar_para_fala(texto)

    if not any(c.isalnum() for c in texto):
        return None

    perfil = perfil or perfil_de_voz()
    voz = carregar()
    chave = (texto, _modelo, tuple(sorted(perfil.items())))

    with _gerar:
        if chave in _cache:
            _cache.move_to_end(chave)
            return _cache[chave]

        taxa = voz.config.sample_rate
        natural = voz.config.length_scale or 1.0
        partes = [
            parte.audio_float_array for parte in voz.synthesize(
                texto, SynthesisConfig(
                    length_scale=natural * efeitos.escala_da_sintese(perfil)
                )
            )
        ]

        if not partes:
            return None

        audio = efeitos.tratar(np.concatenate(partes), taxa, perfil)
        # Depois de vírgula a pausa é menor que depois de ponto
        pausa = perfil["intervalo"] * (0.4 if texto[-1] in ",:—" else 1)
        audio = np.append(audio, np.zeros(int(taxa * pausa), dtype=np.float32))

        if len(texto) <= LETRAS_NO_CACHE:
            _cache[chave] = audio

            if len(_cache) > MAXIMO_NO_CACHE:
                _cache.popitem(last=False)

        return audio


def preparar(textos):
    """Deixa frases comuns prontas, em segundo plano e sem atrapalhar."""
    def trabalhar():
        for texto in textos:
            while ocupada():
                time.sleep(0.2)
            try:
                gerar(texto)
            except Exception:
                return
            time.sleep(0.05)

    threading.Thread(target=trabalhar, daemon=True).start()


# FALAR

def _contar(quanto):
    global _pendentes

    with _mudou:
        _pendentes += quanto
        _mudou.notify_all()


def ocupada():
    """Ainda há algo para falar?"""
    return _pendentes > 0


def falando():
    """Texto que está tocando agora, ou uma cadeia vazia."""
    tocando = _atual

    return tocando[1] if tocando else ""


def nivel():
    return _saida.nivel if _saida else 0.0


def eco():
    return _saida.nivel_recente() if _saida else 0.0


def tocado():
    return _saida.tocado() if _saida and _saida.aberta else None


def falar(texto, turno=None):
    """Põe um trecho na fila. Só espera se a fila estiver cheia."""
    turno = turno or Turno()
    _contar(1)

    while not turno.cancelado.is_set():
        try:
            _textos.put((turno, texto), timeout=0.2)
            return turno

        except queue.Full:
            continue

    _contar(-1)

    return turno


def esperar(limite=None):
    """Espera terminar de falar. Devolve False se passar do limite."""
    with _mudou:
        return _mudou.wait_for(lambda: _pendentes <= 0, limite)


def abrir_saida():
    """Abre o som antes de precisar dele, para não atrasar a primeira palavra."""
    def abrir():
        try:
            carregar()
            _saida.abrir()
        except Exception as erro:
            print(f"Não consegui abrir o alto-falante: {erro}")

    threading.Thread(target=abrir, daemon=True).start()


def descansar():
    """Fecha o som depois de um tempo parado."""
    if _saida and _saida.aberta and not ocupada() and time.monotonic() - _saida.parado_desde > 20:
        _saida.fechar()


def fechar():
    if _saida:
        _saida.fechar()


def pausar():
    if _saida:
        _saida.pausar()


def continuar():
    if _saida:
        _saida.continuar()


def cancelar(turno=None):
    """Para agora e esquece o que faltava falar."""
    if turno:
        turno.cancelado.set()

    while True:
        try:
            outro, _ = _textos.get_nowait()
        except queue.Empty:
            break

        outro.cancelado.set()
        _contar(-1)

    tocando = _atual

    if tocando:
        tocando[0].cancelado.set()

    if _saida:
        _saida.cancelar()


def _trabalhar():
    while True:
        turno, texto = _textos.get()

        try:
            # Não adianta demais: se ele for interrompido, é trabalho perdido
            while (_saida and _saida.segundos_na_fila() > MAXIMO_ADIANTADO
                   and not turno.cancelado.is_set()):
                time.sleep(0.05)

            audio = None if turno.cancelado.is_set() else gerar(texto)

            if audio is None or turno.cancelado.is_set():
                _contar(-1)
                continue

            if turno.medicao:
                turno.medicao.marcar("voz")

            _saida.abrir()

        except Exception as erro:
            print(f"Erro na voz: {erro}")
            registrar_erro(erro)
            _ao_falar(texto)       # sem som, ao menos aparece no painel
            _contar(-1)
            continue

        _saida.tocar(audio, _comecou(turno, texto), _terminou(turno, texto),
                     turno.cancelado)


def _comecou(turno, texto):
    def avisar(momento):
        global _atual

        if turno.cancelado.is_set():
            return

        _atual = (turno, texto)
        turno.falado.append(texto)

        if turno.medicao:
            turno.medicao.marcar("audio", momento)

        _ao_falar(texto)

    return avisar


def _terminou(turno, texto):
    def avisar():
        global _atual

        if _atual == (turno, texto):
            _atual = None

        _contar(-1)

    return avisar


threading.Thread(target=_trabalhar, daemon=True).start()


if __name__ == "__main__":
    from config import PERFIS_DE_VOZ

    # Toca o mesmo texto nos perfis, para comparar
    for perfil in PERFIS_DE_VOZ.values():
        print(perfil["nome"])
        audio_pronto = gerar(
            f"Perfil {perfil['nome']}. Bom dia, senhor. Vejamos o que o "
            "universo reservou para complicar nossa agenda.", perfil
        )
        _saida.abrir()
        fim = threading.Event()
        _saida.tocar(audio_pronto, None, fim.set)
        fim.wait()
        time.sleep(0.4)

    fechar()
