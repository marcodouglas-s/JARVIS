"""Coordena tudo: escuta, decide quem responde, fala e aceita interrupções."""

import difflib
import os
import re
import threading
import time

import automacao
import cerebro
import config
import memoria
import nuvem
import ouvido
import painel
import voz

from audio import SemMicrofone
from config import ajustes
from desempenho import Medicao
from personalidade import ajustar, frase, frases_comuns
from registro import registrar_erro
from texto import eh_interrupcao, normalizar

# Jeitos como o reconhecimento de voz costuma escrever "Jarvis"
NOMES = {"jarvis", "javis", "jarves", "jarvez", "jarbas", "djarvis", "charvis",
         "jarviz", "djarvez", "xarvis", "jarvi", "javes", "javes", "jarve", "djaves"}

DESPEDIDAS = {
    "sair", "encerrar", "desligar", "pode desligar", "pode encerrar",
    "encerra", "desliga", "se desliga", "desligue", "desligue se"
}


def eh_jarvis(palavra):
    palavra = normalizar(palavra)

    return palavra in NOMES or (
        difflib.SequenceMatcher(None, palavra, "jarvis").ratio() >= 0.8
    )


def separar_chamado(texto):
    """Devolve (foi chamado?, comando sem o nome)."""

    for achou in re.finditer(r"\w+", texto):

        if eh_jarvis(achou[0]):
            antes = texto[:achou.start()].strip(" ,.!")
            depois = texto[achou.end():].strip(" ,.!")

            # "Jarvis, abre o YouTube" ou "abre o YouTube, Jarvis"
            return True, depois if normalizar(depois) else antes

    return False, texto


def comando_fechado(texto):
    """Comando completo: pode agir sem esperar o fim da pausa."""
    comando = automacao.interpretar(separar_chamado(texto)[1])

    return bool(comando and comando.fechado)


class Jarvis:

    def __init__(self):
        self.encerrar = threading.Event()
        self.mudo = False
        self.conversando = False
        self.turno = None
        self.escuta = ouvido.Escuta(
            foi_chamado=lambda texto: separar_chamado(texto)[0],
            comando_fechado=comando_fechado,
            ao_medir=self._medir,
            ao_mudar=lambda estado: painel.publicar(estado=estado, nivel=0),
            deve_parar=self._deve_parar
        )
        painel.configurar({
            "desligar": self.desligar,
            "parar": self.parar_de_falar,
            "microfone": self.mudar_microfone,
            "ajustes": self.ler_ajustes,
            "modo": self.mudar_modo,
            "personalidade": self.mudar_personalidade,
            "perfil": self.mudar_perfil,
            "voz": self.mudar_voz,
            "voz_restaurar": self.restaurar_voz,
            "testar_voz": self.testar_voz,
            "interromper": self.mudar_interromper,
            "palavras_trabalho": self.mudar_palavras_trabalho,
            "memorias": memoria.listar,
            "memoria_guardar": lambda texto, tipo=None: memoria.guardar(texto, tipo),
            "memoria_corrigir": lambda id, texto=None, tipo=None:
                memoria.corrigir(id, texto, tipo),
            "memoria_excluir": lambda id: memoria.excluir(id),
        })

    # PAINEL

    def _medir(self, volume):
        painel.publicar(nivel=round(volume, 3))

    def _mostrar_voz(self):
        """O círculo acompanha o volume que está saindo no alto-falante."""
        falava = False

        while not self.encerrar.is_set():
            fala = voz.ocupada()

            if fala or falava:
                painel.publicar(nivel=round(voz.nivel(), 3))

            falava = fala
            time.sleep(0.05 if fala else 0.15)

    def _ao_falar(self, texto):
        medicao = self.turno.medicao if self.turno else None
        tempo = medicao.etapa("primeiro_audio") if medicao else None
        campos = {"tempo": round(tempo, 1)} if tempo is not None else {}
        painel.publicar(estado="falando", jarvis=texto, **campos)

    def _mostrar_cerebro(self):
        painel.publicar(cerebro=(
            "Groq" if nuvem.disponivel() else "só neste PC"
        ))

    def ler_ajustes(self):
        return {
            "modo": ajustes["modo"],
            "tem_chave": bool(nuvem.CHAVE),
            "personalidade": ajustes["personalidade"],
            "perfil": ajustes["voz"]["perfil"],
            "perfis": {c: p["nome"] for c, p in config.PERFIS_DE_VOZ.items()},
            "voz": {c: v for c, v in config.perfil_de_voz().items()
                    if c in config.LIMITES_VOZ},
            "limites": config.LIMITES_VOZ,
            "interromper": ajustes["escuta"]["interromper"],
            "palavras_trabalho": ajustes["palavras_trabalho"],
        }

    def mudar_modo(self, modo):
        if modo == "nuvem" and not nuvem.CHAVE:
            raise ValueError("Não há chave do Groq salva neste PC.")

        config.mudar_modo(modo)
        self._mostrar_cerebro()
        cerebro.aquecer()

    def mudar_personalidade(self, nome, valor):
        config.mudar_personalidade(nome, valor)

        if not nuvem.disponivel():
            cerebro.aquecer()      # a IA do PC relê as instruções agora

    def mudar_perfil(self, perfil):
        config.mudar_perfil(perfil)
        return self.ler_ajustes()

    def mudar_voz(self, nome, valor):
        config.mudar_voz(nome, valor)

    def restaurar_voz(self):
        config.restaurar_voz()
        return self.ler_ajustes()

    def testar_voz(self):
        self.parar_de_falar()
        voz.falar("Bom dia, senhor. Todos os sistemas operam dentro do esperado.")

    def mudar_interromper(self, ligado):
        ajustes["escuta"]["interromper"] = bool(ligado)
        config.salvar()

    def mudar_palavras_trabalho(self, palavras):
        ajustes["palavras_trabalho"] = [
            p.strip() for p in palavras if isinstance(p, str) and p.strip()
        ][:100]
        config.salvar()

    def mudar_microfone(self, ligado):
        self.mudo = not ligado
        painel.publicar(microfone=ligado)

    def parar_de_falar(self):
        voz.cancelar(self.turno)

    def desligar(self):
        self.encerrar.set()
        voz.cancelar(self.turno)

        # Garantia: se algo travar, fecha assim mesmo
        saida = threading.Timer(4, os._exit, [0])
        saida.daemon = True
        saida.start()

    # ESCUTA

    def _deve_parar(self, gravando=False):
        return (self.encerrar.is_set() or self.mudo
                or not gravando and voz.ocupada())

    def avisar(self, texto):
        """Timer que terminou, mesmo no meio de outra coisa."""
        print(f"\n⏰ {texto}")
        painel.publicar(timers=automacao.listar_timers())
        voz.falar(texto)

    def acompanhar(self, turno=None, trabalho=None):
        """Espera o Jarvis pensar e falar, atento a interrupções.

        Devolve o novo pedido, se a pessoa interromper já pedindo outra coisa.
        """
        def ativo():
            if turno and turno.cancelado.is_set():
                return False
            return bool(trabalho and trabalho.is_alive()) or voz.ocupada()

        if self.mudo or not self.escuta.microfone.ligado:
            while ativo() and not self.encerrar.is_set():
                time.sleep(0.03)
            return None

        resultado = self.escuta.vigiar(ativo)

        if resultado:
            motivo, texto = resultado
            print(f"\n[interrompido: {texto}]")
            voz.cancelar(turno)
            self.conversando = True

            if motivo == "chamado":
                self.escuta.microfone.limpar()
                return self.escuta.ouvir_pedido()

            if motivo == "pedido" and separar_chamado(texto)[1]:
                agora = time.perf_counter()
                return ouvido.Fala(texto, True, {"parou": agora, "texto": agora})

        # O fim da própria voz ainda pode estar no ar
        self.escuta.microfone.limpar()

        for _ in range(3):
            if voz.ocupada() or self._deve_parar(gravando=True):
                break
            self.escuta.microfone.ler()

        return None

    # RESPOSTAS

    def _especial(self, comando):
        """Comandos sobre o próprio Jarvis. Devolve a resposta ou None."""
        limpo = normalizar(comando)

        if re.fullmatch(r"(?:abr[ae]|abrir|mostr[ae]|mostrar) (?:o |seu )?painel", limpo):
            return ajustar("Aqui está, senhor." if painel.abrir()
                           else "O painel não está disponível, senhor.")

        if re.fullmatch(r"(?:entr[ae]|entrar|fic[ae]|volt[ae]|pode ficar)?\s*(?:em |no |para o )?"
                        r"modo (?:de )?espera|pode descansar|descans[ae]", limpo):
            self.conversando = False
            return frase("espera")

        if re.fullmatch(r"(?:desativ[ae]|deslig[ae]|desligue) (?:o |seu )?microfone", limpo):
            self.mudar_microfone(False)
            return ajustar("Microfone desativado, senhor. Para voltar, use o painel.")

        achou = re.fullmatch(r"(?:\w+ )?(?:o |em |para o )?modo (local|nuvem)|"
                             r"us(?:a|e|ar) (?:a )?(nuvem)", limpo)

        if achou:
            modo = achou[1] or achou[2]

            if modo == "nuvem" and not nuvem.CHAVE:
                return ajustar("Não há chave do Groq neste computador, senhor.")

            self.mudar_modo(modo)
            return ajustar(
                "Modo local, senhor. A partir de agora, nada sai deste computador."
                if modo == "local" else "Nuvem ligada, senhor."
            )

        achou = re.search(r"\b(?:voz|perfil)\b.*\b(classic[oa]|cinematografic[oa]|"
                          r"executiv[oa]|faber|original)\b", limpo)

        if achou and re.match(r"(?:us[ae]|mud[ae]|troc[ae]|coloca|coloque|ativ[ae]|voz|perfil)\b",
                              limpo):
            perfil = {"clas": "classico", "cine": "cinematografico",
                      "exec": "executivo"}.get(achou[1][:4], "faber")
            config.mudar_perfil(perfil)
            return ajustar(f"Esta é a voz {config.PERFIS_DE_VOZ[perfil]['nome']}, senhor.")

        return None

    def _pensar(self, comando, turno, medicao):
        try:
            for parte in cerebro.pensar(comando, turno, medicao):
                medicao.marcar("frase")
                print(parte, end=" ", flush=True)
                voz.falar(parte, turno)

        except Exception as erro:
            print(f"\nERRO: {erro}")
            registrar_erro(erro)

            if not turno.cancelado.is_set():
                voz.falar(ajustar(
                    f"{erro}" if isinstance(erro, RuntimeError)
                    else "Tive um problema para responder, senhor."
                ), turno)

    def atender(self, fala):
        """Responde uma fala. Devolve o próximo pedido, se for interrompido."""
        _, comando = separar_chamado(fala.texto)
        medicao = Medicao(**fala.momentos)
        turno = self.turno = voz.Turno(medicao)
        trabalho = None
        self.conversando = True

        print(f"\nVocê: {fala.texto}")
        painel.publicar(voce=fala.texto, jarvis="", aviso="")

        # "Deixa pra lá", "chega": volta a esperar, sem discurso
        if eh_interrupcao(comando) and not automacao.esperando_confirmacao():
            self.conversando = False
            return None

        limpo = normalizar(comando)

        if limpo in DESPEDIDAS:
            voz.falar(frase("adeus"), turno)
            voz.esperar(6)
            self.desligar()
            return None

        medicao.tipo = "comando"
        resposta = (frase("sim") if limpo in {"", "ei", "hey", "rei", "oi", "ola"}
                    else self._especial(comando))

        if resposta is None:
            acao = automacao.interpretar(comando)

            if acao:
                painel.publicar(estado="executando", nivel=0)

                try:
                    resposta = acao.fazer()
                except Exception as erro:
                    registrar_erro(erro)
                    print(f"ERRO: {erro}")
                    resposta = ajustar("Não consegui fazer isso, senhor. "
                                       "O motivo está no registro de erros.")

                cerebro.conversa.acrescentar(
                    comando, resposta,
                    so_local=ajustes["modo"] == "local" or memoria.eh_trabalho(comando)
                )

        if resposta is not None:
            medicao.marcar("frase")
            print(f"Jarvis: {resposta}")
            voz.falar(resposta, turno)
        else:
            medicao.tipo = "ia"
            painel.publicar(estado="pensando", nivel=0)
            print("Jarvis: ", end="")
            trabalho = threading.Thread(
                target=self._pensar, args=(comando, turno, medicao), daemon=True
            )
            trabalho.start()

        painel.publicar(timers=automacao.listar_timers())
        proxima = self.acompanhar(turno, trabalho)

        if medicao.tipo == "ia":
            painel.publicar(cerebro=(
                "só neste PC" if ajustes["modo"] == "local"
                else "Groq" if cerebro.quem_respondeu == "Groq"
                else f"IA do PC ({cerebro.porque_no_pc})"
            ), timers=automacao.listar_timers())

        medicao.marcar("fim")
        medicao.salvar()
        print(f"\n[{medicao.resumo()}]")

        return proxima

    # CICLO PRINCIPAL

    def _carregar(self):
        """Ouvido e voz carregam ao mesmo tempo, uma vez só."""
        partes = [ouvido.em_paralelo(ouvido.carregar), ouvido.em_paralelo(voz.carregar)]
        automacao.configurar_aviso(self.avisar)
        automacao.preparar()
        voz.configurar(self._ao_falar)
        cerebro.aquecer()

        for parte in partes:
            parte.result()

        threading.Thread(target=self._mostrar_voz, daemon=True).start()

    def _passo(self):
        """Uma volta do ciclo: esperar, ouvir e responder."""
        if self.mudo:
            self.escuta.desligar()
            painel.publicar(estado="falando" if voz.ocupada() else "mudo")
            self.conversando = False
            time.sleep(0.1)
            return

        self.escuta.ligar()

        if voz.ocupada():
            self.acompanhar()
            return

        painel.publicar(
            estado="ouvindo" if self.conversando else "espera", aviso="", nivel=0
        )
        self.turno = None

        if self.conversando:
            fala = self.escuta.ouvir(ajustes["escuta"]["janela_conversa"])
        else:
            voz.descansar()
            fala = (self.escuta.aguardar_nome() if self.escuta.por_detector()
                    else self.escuta.ouvir())

        if fala is None:
            if not voz.ocupada():
                self.conversando = False
            return

        while fala and not self.encerrar.is_set():
            if not normalizar(fala.texto):
                return              # só barulho
            fala = self.atender(fala)

    def iniciar(self):
        print("=" * 45)
        print(f"        J.A.R.V.I.S. {config.VERSAO}")
        print("   Diga \"Hey, Jarvis\" e o que você precisa")
        print("=" * 45)

        if painel.iniciar() == painel.JA_ABERTO:
            print("Já existe um Jarvis aberto. Abri o painel dele.")
            painel.mostrar_janela()
            return

        self._mostrar_cerebro()
        self._carregar()
        painel.publicar(
            chamado="Hey, Jarvis" if self.escuta.por_detector() else "Jarvis"
        )
        voz.falar(frase("pronto"))
        voz.preparar(frases_comuns())

        falhas = 0

        while not self.encerrar.is_set():
            try:
                self._passo()
                falhas = 0

            except KeyboardInterrupt:
                print("\nJarvis encerrado.")
                self.desligar()

            except Exception as erro:
                falhas += 1
                self._tratar_falha(erro, falhas)

        self.escuta.desligar()
        voz.fechar()

    def _tratar_falha(self, erro, falhas):
        sem_microfone = isinstance(erro, SemMicrofone)
        print(f"\nERRO: {erro}")

        if falhas == 1:
            registrar_erro(erro)
            voz.falar(ajustar(
                "Perdi o microfone, senhor. Vou continuar procurando."
                if sem_microfone else "Tive um problema, senhor. Já me recuperei."
            ))
            voz.esperar(8)

        self.conversando = False
        painel.publicar(estado="erro", nivel=0, aviso=(
            "Microfone não encontrado. Verifique se ele está conectado."
            if sem_microfone else str(erro)[:150]
        ))

        # Tenta de novo cada vez mais devagar, até 15 segundos
        self.encerrar.wait(min(2 ** falhas, 15) if sem_microfone else 1)

        if sem_microfone and not self.encerrar.is_set() and not self.mudo:
            try:
                self.escuta.recuperar()
            except SemMicrofone:
                pass


def iniciar():
    Jarvis().iniciar()


if __name__ == "__main__":
    iniciar()
    painel.publicar(estado="desligado", voce="", jarvis="", timers=[])
    time.sleep(0.4)
