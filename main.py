import difflib
import re
import threading
import time

import nuvem

from automacao import configurar_aviso, executar, normalizar
from cerebro import pensar
from ouvido import melhorar, ouvir
from voz import enfileirar, esperar, falar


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


def avisar(texto):
    """Chamado quando um timer termina, mesmo no meio da escuta."""
    aviso_tocou.set()
    print(f"\n⏰ {texto}")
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


def responder(comando):

    resposta = executar(comando)

    if resposta:
        print(f"Jarvis: {resposta}")
        falar(resposta)
        return

    for trecho in pensar(comando):
        enfileirar(trecho)

    esperar()


def iniciar():

    print("=" * 45)
    print("        J.A.R.V.I.S. 4.0")
    print("   Diga \"Jarvis\" e o que você precisa")
    print("=" * 45)

    if nuvem.CHAVE:
        print("Cérebro: Groq (reserva: IA do PC)")
    else:
        print("Cérebro: IA do PC (chave do Groq não encontrada)")

    configurar_aviso(avisar)
    falar("Sistemas prontos. É só me chamar, senhor.")

    conversando = False
    print("\n💤 Aguardando você chamar...")

    while True:

        try:

            esperar()
            aviso_tocou.clear()

            if conversando:
                texto = ouvir(espera=JANELA_CONVERSA)
            else:
                texto = ouvir(espera=ESPERA_CHAMADO, silencioso=True)

            chamado, comando = separar_chamado(texto)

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

            # Daqui para frente é com você: usa o ouvido mais preciso
            texto = melhorar(texto)
            comando = separar_chamado(texto)[1]

            print(f"\nVocê: {texto}")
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
            enfileirar("Desculpe, senhor. Tive um problema. Veja o terminal.")
            time.sleep(1)


if __name__ == "__main__":
    iniciar()
