import difflib
import itertools
import re
import threading
import time

import cerebro
import nuvem
import ouvido
import painel
import voz

from automacao import configurar_aviso, executar, listar_timers, normalizar
from cerebro import pensar
from registro import registrar_erro
from voz import configurar_ao_falar, enfileirar, esperar, falar


# CONFIGURAÇÕES
JANELA_CONVERSA = 6   # segundos em que dá para continuar sem dizer "Jarvis"
ESPERA_CHAMADO = 60   # de quanto em quanto tempo a escuta é reiniciada

# Jeitos como o reconhecimento de voz costuma escrever "Jarvis"
NOMES = {"jarvis", "javis", "jarves", "jarvez", "jarbas", "djarvis", "charvis"}

DESPEDIDAS = {
    "sair", "encerrar", "desligar", "pode desligar", "pode encerrar",
    "encerra", "desliga", "se desliga"
}

aviso_tocou = threading.Event()
frases = itertools.count(1)
cronometro = {}   # momentos da resposta atual


def ao_falar(texto, onda):
    """Cada frase aparece no painel no momento em que é falada."""
    onda["id"] = next(frases)

    if "parou" in cronometro and "falou" not in cronometro:
        cronometro["falou"] = time.perf_counter()
        painel.publicar(
            tempo=round(cronometro["falou"] - cronometro["parou"], 1)
        )

    painel.publicar(estado="falando", jarvis=texto, onda=onda)


def avisar(texto):
    """Chamado quando um timer termina, mesmo no meio da escuta."""
    aviso_tocou.set()
    print(f"\n⏰ {texto}")
    painel.publicar(timers=listar_timers())
    enfileirar(texto)


def eh_jarvis(palavra):
    palavra = normalizar(palavra)

    return palavra in NOMES or (
        difflib.SequenceMatcher(None, palavra, "jarvis").ratio() >= 0.8
    )


def separar_chamado(texto):
    """Devolve (foi chamado?, comando sem o nome)."""

    for achou in re.finditer(r"\w+", texto):

        if eh_jarvis(achou[0]):
            antes = texto[:achou.start()].strip(" ,.!?")
            depois = texto[achou.end():].strip(" ,.!?")

            # "Jarvis, abre o YouTube" ou "abre o YouTube, Jarvis"
            return True, depois or antes

    return False, texto


def mostrar_tempo():
    if "falou" in cronometro:
        parou, entendeu, falou = (
            cronometro[m] for m in ("parou", "entendeu", "falou")
        )
        print(f"[respondeu em {falou - parou:.1f}s: "
              f"ouvir {entendeu - parou:.1f}s, "
              f"pensar e falar {falou - entendeu:.1f}s]")

    cronometro.clear()


def responder(comando):

    if re.fullmatch(r"(?:abr[ae]|abrir|mostr[ae]|mostrar) (?:o |seu )?painel",
                    normalizar(comando)):
        resposta = ("Aqui está, senhor." if painel.abrir()
                    else "O painel não está disponível, senhor.")
    else:
        resposta = executar(comando)

    painel.publicar(timers=listar_timers())

    if resposta:
        print(f"Jarvis: {resposta}")
        falar(resposta)
        return

    for trecho in pensar(comando):
        enfileirar(trecho)

    painel.publicar(cerebro=cerebro.ultimo_cerebro, timers=listar_timers())
    esperar()


def iniciar():

    print("=" * 45)
    print("        J.A.R.V.I.S. 5.2")
    print("   Diga \"Jarvis\" e o que você precisa")
    print("=" * 45)

    if nuvem.CHAVE:
        print("Cérebro: Groq (reserva: IA do PC)")
    else:
        print("Cérebro: IA do PC (chave do Groq não encontrada)")

    painel.publicar(cerebro="Groq" if nuvem.CHAVE else "IA do PC")

    if painel.iniciar() == painel.JA_ABERTO:
        print("Já existe um Jarvis aberto. Abri o painel dele.")
        painel.mostrar_janela()
        return

    configurar_aviso(avisar)
    configurar_ao_falar(ao_falar)
    ouvido.configurar(
        ao_medir=lambda volume: painel.publicar(nivel=round(volume, 4)),
        ao_mudar=lambda estado: painel.publicar(estado=estado, nivel=0)
    )

    ouvido.preparar()
    nuvem.aquecer()
    falar("Sistemas prontos. É só me chamar, senhor.")
    voz.preparar("Sim, senhor?", "Feito, senhor.", "Volume aumentado, senhor.",
                 "Volume reduzido, senhor.", "Anotado, senhor.")

    erros_seguidos = 0
    conversando = False
    print("\n💤 Aguardando você chamar...")

    while True:

        try:

            esperar()
            mostrar_tempo()
            aviso_tocou.clear()
            painel.publicar(estado="ouvindo" if conversando else "espera", nivel=0)

            if conversando:
                texto = ouvido.ouvir(espera=JANELA_CONVERSA)
                chamado = separar_chamado(texto)[0]
            else:
                texto, chamado = ouvido.aguardar_chamado(
                    ESPERA_CHAMADO, lambda fala: separar_chamado(fala)[0]
                )

            erros_seguidos = 0

            # O microfone pode ter captado o próprio Jarvis avisando
            if aviso_tocou.is_set() and not chamado:
                continue

            if not texto or not (chamado or conversando):

                if texto:
                    print(f"[ignorado: {texto}]")

                if conversando:
                    print("\n💤 Aguardando você chamar...")

                conversando = False
                continue

            cronometro.update(
                parou=ouvido.parou_de_falar, entendeu=time.perf_counter()
            )
            comando = separar_chamado(texto)[1]

            print(f"\nVocê: {texto}")
            painel.publicar(estado="pensando", jarvis="", voce=texto)
            conversando = True

            if normalizar(comando) in {"", "ei", "oi", "ola"}:
                falar("Sim, senhor?")
                continue

            if normalizar(comando) in DESPEDIDAS:
                falar("Até logo, senhor.")
                break

            responder(comando)

        except KeyboardInterrupt:
            print("\nJarvis encerrado.")
            break

        except Exception as erro:
            print(f"\nERRO: {erro}")
            registrar_erro(erro)
            erros_seguidos += 1
            conversando = False

            # Se o problema continuar (microfone desconectado, por exemplo),
            # avisa uma vez só e tenta de novo cada vez mais devagar
            if erros_seguidos == 1:
                enfileirar("Desculpe, senhor. Tive um problema.")

            time.sleep(min(2 ** erros_seguidos, 30))


if __name__ == "__main__":
    iniciar()
    painel.publicar(estado="desligado", voce="", jarvis="", timers=[])
    time.sleep(0.3)
