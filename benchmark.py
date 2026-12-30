"""Mede o Jarvis neste computador e compara com o jeito da versão 5.2.

    python benchmark.py             mede e grava benchmark.md
    python benchmark.py --ajustar   também escolhe o melhor número de threads
    python benchmark.py --uso       mostra os tempos do seu uso real

Não usa o microfone nem toca som. As frases de teste são geradas pela própria
voz do Jarvis. Com a nuvem ligada, gasta duas chamadas de voz e três de IA do
limite do Groq.
"""

import platform
import re
import statistics
import sys
import threading
import time

import numpy as np

import cerebro
import config
import desempenho
import nuvem
import ouvido
import sistema
import voz

from eco import Cancelador, Reamostrador
from texto import separar_frase

FALA = "Jarvis, me explica por que o céu é azul durante o dia."
RESPOSTA = ("A luz do sol se espalha no ar quando encontra as moléculas da atmosfera, "
            "senhor, e a parte azul se espalha muito mais do que as outras. ")


def cronometrar(funcao, vezes=5):
    tempos = []

    for _ in range(vezes):
        inicio = time.perf_counter()
        funcao()
        tempos.append(time.perf_counter() - inicio)

    return statistics.median(tempos)


def dividir_52(trecho, primeira=True):
    """Como a versão 5.2 escolhia o primeiro trecho para falar."""
    achou = re.search(r"[.!?;]+\s", trecho)

    if achou:
        return trecho[:achou.end()]

    virgula = trecho.find(", ", 18)

    return trecho[:virgula + 1] if virgula >= 0 else None


def primeiro_trecho(dividir, letras_por_segundo):
    """(trecho, segundos até ele ficar pronto depois da primeira palavra)."""
    juntado = ""

    for palavra in re.findall(r"\S+\s*", RESPOSTA):
        juntado += palavra
        trecho = dividir(juntado)

        if trecho:
            return trecho, len(juntado) / letras_por_segundo

    return RESPOSTA, len(RESPOSTA) / letras_por_segundo


def medir_ia(gerar):
    """(segundos até a primeira palavra, letras por segundo)."""
    inicio = time.perf_counter()
    primeira = None
    letras = 0

    for tipo, *conteudo in gerar():
        primeira = primeira or time.perf_counter() - inicio
        letras += len(str(conteudo[0]))

    duracao = time.perf_counter() - inicio - (primeira or 0)

    return primeira, letras / max(duracao, 0.01)


def mensagens(na_nuvem, pergunta):
    return cerebro.montar_mensagens(pergunta, na_nuvem)


def main():
    linhas = [f"# Benchmark do Jarvis {config.VERSAO}", ""]

    def anotar(texto=""):
        print(texto)
        linhas.append(texto)

    anotar(f"- Data: {time.strftime('%d/%m/%Y %H:%M')}")
    anotar(f"- Computador: {platform.processor()}, {sistema.nucleos()} núcleos, "
           f"Python {platform.python_version()}")
    uso = sistema.uso_do_computador()

    if uso:
        anotar(f"- Antes de começar: processador em {uso[0]:.0f}%, "
               f"memória em {uso[1]:.0f}% de {uso[3]:.0f} GB")

    anotar()
    anotar("## Cada etapa")
    anotar()
    anotar("| Etapa | Tempo | Como foi medido |")
    anotar("|---|---|---|")

    def etapa(nome, segundos, metodo):
        anotar(f"| {nome} | {segundos * 1000:.0f} ms | {metodo} |")
        return segundos

    # Carregamento
    inicio = time.perf_counter()
    voz.carregar()
    etapa("Carregar a voz", time.perf_counter() - inicio, "uma vez")
    inicio = time.perf_counter()
    ouvido.carregar()
    etapa("Carregar o ouvido", time.perf_counter() - inicio,
          "uma vez, com a primeira transcrição")

    # Fala de teste em 16 kHz
    perfil = config.PERFIS_DE_VOZ["faber"]
    fala = voz.gerar(FALA, perfil)
    taxa = voz.carregar().config.sample_rate
    bloco = taxa // 50
    conversor = Reamostrador(taxa)
    fala = np.concatenate([
        conversor.processar(fala[i:i + bloco])
        for i in range(0, len(fala) - bloco, bloco)
    ])
    comeco = fala[:int(1.6 * 16000)]

    chamado = etapa("Procurar o \"Jarvis\" (no PC)", cronometrar(
        lambda: ouvido.transcrever_no_pc(comeco)), "mediana de 5")
    no_pc = etapa("Transcrever a fala (no PC)", cronometrar(
        lambda: ouvido.transcrever_no_pc(fala, beam_size=3), 3), "mediana de 3")
    etapa("Detectar voz em 1,2 s de som", cronometrar(
        lambda: ouvido.trechos_com_voz(fala[:19200]), 20), "mediana de 20")

    silencio = np.zeros(800, dtype=np.float32) + 0.01
    cancelador = Cancelador()
    etapa("Cancelar o eco de 50 ms de som", cronometrar(
        lambda: cancelador.limpar(silencio, silencio), 50), "mediana de 50")

    # Primeira fala da resposta, no jeito antigo e no novo
    voz.gerar("Aquecendo.")
    atual = config.perfil_de_voz()
    contador = iter(range(10_000))

    def sintese(trecho):
        # Um número diferente a cada vez impede o uso do áudio já guardado
        return cronometrar(lambda: voz.gerar(f"{next(contador)}. {trecho}", atual))

    novo_trecho, _ = primeiro_trecho(
        lambda t: separar_frase(t, primeira=True)[0], 1e9)
    antigo_trecho, _ = primeiro_trecho(dividir_52, 1e9)
    voz_nova = etapa("Gerar a voz do 1º trecho", sintese(novo_trecho),
                     f"mediana de 5, {len(novo_trecho)} letras")
    voz_antiga = etapa("Gerar a voz do 1º trecho, como na 5.2", sintese(antigo_trecho),
                       f"mediana de 5, {len(antigo_trecho)} letras")
    etapa("Repetir uma frase comum", cronometrar(
        lambda: voz.gerar("Feito, senhor."), 20), "áudio já guardado")

    # Quem responde
    cenarios = []

    if nuvem.disponivel():
        try:
            nuvem.aquecer()
            time.sleep(1)
            na_nuvem = etapa("Transcrever a fala (Groq)", cronometrar(
                lambda: ouvido.transcrever(fala), 2), "mediana de 2")
            medidas = [
                medir_ia(lambda: nuvem.conversar(mensagens(True, pergunta), []))
                for pergunta in ("Por que o céu é azul?", "O que é uma maré?",
                                 "Como nasce um rio?")
            ]
            palavra = etapa("Primeira palavra da IA (Groq)", statistics.median(
                m[0] for m in medidas), "mediana de 3")
            cenarios.append(("Nuvem", na_nuvem, palavra,
                             statistics.median(m[1] for m in medidas), chamado))

        except nuvem.SemNuvem as erro:
            anotar(f"| Groq | não medido | {erro} |")

    try:
        parar = threading.Event()
        frio, _ = medir_ia(lambda: cerebro.conversar_ollama(
            mensagens(False, "Diga oi."), parar))
        etapa("Primeira palavra da IA do PC, fria", frio,
              "uma vez, com o modelo descarregado ou as instruções novas")
        medidas = [
            medir_ia(lambda: cerebro.conversar_ollama(mensagens(False, pergunta), parar))
            for pergunta in ("Por que o céu é azul?", "O que é uma maré?",
                             "Como nasce um rio?")
        ]
        quente = etapa("Primeira palavra da IA do PC, aquecida", statistics.median(
            m[0] for m in medidas), "mediana de 3")
        cenarios.append(("Só neste PC", no_pc, quente,
                         statistics.median(m[1] for m in medidas), chamado))

    except Exception as erro:
        anotar(f"| IA do PC | não medido | {erro} |")

    # Total
    anotar()
    anotar("## De você parar de falar até ele começar a responder")
    anotar()
    anotar("Calculado com as etapas medidas acima, durante uma conversa. O jeito da "
           "5.2 esperava 0,6 s de pausa para só então transcrever; o novo transcreve "
           "a partir de 0,3 s e confirma aos 0,5 s.")
    anotar()
    anotar("| Modo | Como na 5.2 | Agora | Melhora |")
    anotar("|---|---|---|---|")

    for nome, ouvir, palavra, ritmo, _ in cenarios:
        _, espera_nova = primeiro_trecho(
            lambda t: separar_frase(t, primeira=True)[0], ritmo)
        _, espera_antiga = primeiro_trecho(dividir_52, ritmo)
        antes = 0.6 + ouvir + palavra + espera_antiga + voz_antiga
        agora = max(ajuste("fim_da_fala"), ouvido.PAUSA_ANTECIPAR + ouvir) + (
            palavra + espera_nova + voz_nova)
        anotar(f"| {nome} | {antes:.2f} s | {agora:.2f} s | "
               f"{(1 - agora / antes) * 100:.0f}% |")

    if not cenarios:
        anotar("| Nenhum | não medido | não medido | |")

    cpu, ram = sistema.uso_do_jarvis()

    if ram:
        anotar()
        anotar(f"Memória usada por este teste: {ram:.0f} MB. "
               "O Ollama usa a dele à parte.")

    if "--ajustar" in sys.argv:
        anotar()
        ajustar_threads(comeco, anotar)

    (config.PASTA / "benchmark.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print("\nGravado em benchmark.md")


def ajuste(nome):
    return config.ajustes["escuta"][nome]


def ajustar_threads(comeco, anotar):
    from faster_whisper import WhisperModel

    anotar("## Melhor número de threads para o ouvido")
    anotar()
    resultados = {}

    for quantas in (2, 4, 6, 8):
        if quantas > (sistema.nucleos() or 4) * 2:
            break

        ouvido._modelo = WhisperModel(
            config.MODELO_OUVIDO, device="cpu", compute_type="int8",
            cpu_threads=quantas, local_files_only=True
        )
        ouvido.transcrever_no_pc(comeco)
        resultados[quantas] = cronometrar(lambda: ouvido.transcrever_no_pc(comeco))
        anotar(f"- {quantas} threads: {resultados[quantas] * 1000:.0f} ms")

    # Com diferença pequena, prefere menos threads: sobra processador para a voz
    menor = min(resultados.values())
    escolha = min(q for q, t in resultados.items() if t <= menor * 1.07)
    config.ajustes["escuta"]["threads"] = escolha
    config.salvar()
    anotar(f"\nEscolhido: {escolha} threads. Vale na próxima vez que o Jarvis ligar.")


def mostrar_uso():
    grupos = desempenho.medianas()

    if not grupos:
        print("Ainda não há medições. Use o Jarvis e tente de novo.")

    for (tipo, modo), (quantidade, tempos) in grupos.items():
        print(f"\n{'Comandos' if tipo == 'comando' else 'Perguntas à IA'} "
              f"({modo}), {quantidade} vezes:")

        for nome, segundos in tempos.items():
            print(f"  {desempenho.ETAPAS[nome][0]:42} {segundos:6.2f} s")


if __name__ == "__main__":
    mostrar_uso() if "--uso" in sys.argv else main()
