"""Os 14 cenários de uso, com som de verdade numa sala virtual.

Leva cerca de 3 minutos, porque as conversas acontecem em tempo real.
"""

import gc
import threading
import time
import unittest

import numpy as np

from apoio import Sala, Servidor, instalar_som, isolar, tem_voz_instalada

PASTA_TESTE = isolar()
SALA = Sala()
WHISPER = instalar_som(SALA)

import automacao
import cerebro
import config
import desempenho
import main
import memoria
import nuvem
import painel
import voz

try:
    import psutil
except ImportError:
    psutil = None

LONGA = ("Os buracos negros nascem de estrelas enormes, senhor. O núcleo desaba em "
         "menos de um segundo. O que sobra é um ponto muito denso. Os maiores ficam "
         "no centro das galáxias. O nosso está longe daqui e bem tranquilo.")


@unittest.skipUnless(tem_voz_instalada(), "a voz pt_BR-faber-medium não está instalada")
class Cenarios(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.servidor = Servidor(SALA)
        nuvem.URL = cls.servidor.endereco
        nuvem.CHAVE = "chave-de-teste"
        cerebro.URL_OLLAMA = cls.servidor.endereco + "/ollama"
        cerebro._ligar_ollama = lambda: False
        painel.iniciar = lambda janela=True: painel.LIGADO
        painel.mostrar_janela = lambda: None
        automacao._abrir_site = lambda endereco: cls.abertos.append(endereco)
        automacao._tecla = lambda codigo, vezes=1: None
        automacao.preparar = lambda: None
        cls.abertos = []
        cls.falas = {}

        cls.jarvis = main.Jarvis()
        ao_falar = cls.jarvis._ao_falar
        cls.ditos = []
        cls.jarvis._ao_falar = lambda t: (cls.ditos.append(t), ao_falar(t))
        cls.linha = threading.Thread(target=cls.jarvis.iniciar, daemon=True)
        cls.linha.start()
        cls.esperar(lambda: painel._estado["estado"] == "espera", 60)

    @staticmethod
    def esperar(condicao, limite=20):
        fim = time.time() + limite

        while time.time() < fim:
            if condicao():
                return True
            time.sleep(0.02)

        return False

    def estado(self, *nomes, limite=30):
        chegou = self.esperar(lambda: painel._estado["estado"] in nomes, limite)
        self.assertTrue(chegou, f"esperava {nomes}, está em {painel._estado['estado']}")

    def dizer(self, texto, som=None):
        """A pessoa fala. `som` é a grafia que faz o Piper pronunciar direito."""
        som = (som or texto).replace("Jarvis", "Djárvis")

        if som not in self.falas:
            from scipy.signal import resample_poly

            audio = voz.gerar(som, config.PERFIS_DE_VOZ["faber"])
            ativo = np.flatnonzero(np.abs(audio) > 0.02)
            audio = audio[ativo[0]:ativo[-1] + 400]
            self.falas[som] = resample_poly(audio, 320, 147).astype(np.float32) * 0.6

        return SALA.dizer(texto, self.falas[som])

    def perguntar(self, texto, som=None):
        """Fala a partir da espera e devolve o que o Jarvis respondeu."""
        self.estado("espera")
        time.sleep(0.4)
        self.ditos.clear()
        self.dizer(texto, som)
        self.estado("falando")
        self.estado("ouvindo", "espera")

        return " ".join(self.ditos)

    def setUp(self):
        self.servidor.resposta = "Entendido, senhor."
        self.servidor.groq_ligado = True
        config.ajustes["modo"] = "nuvem"
        SALA.ruido, SALA.conectado = 0.0008, True

    # 1 a 4: perguntas e comandos

    def test_01_pergunta_simples(self):
        self.servidor.resposta = "É a capital da França, senhor."
        self.assertIn("França", self.perguntar("Jarvis, o que é Paris?"))

    def test_02_conta_sem_ia(self):
        pedidos = len(self.servidor.recebidos["groq"])
        self.assertIn("56", self.perguntar("Jarvis, quanto é sete vezes oito?"))
        self.assertEqual(len(self.servidor.recebidos["groq"]), pedidos)

    def test_03_pergunta_tecnica_na_ordem_certa(self):
        self.servidor.resposta = ("Um deadlock ocorre quando duas threads se esperam, "
                                  "senhor. A versão 3.12 não muda isso. Ordene os locks.")
        resposta = self.perguntar("Jarvis, o que é um deadlock?")
        self.assertTrue(resposta.endswith("Ordene os locks."), resposta)
        self.assertIn("3.12 não muda", resposta)

    def test_04_comando_local(self):
        pedidos = len(self.servidor.recebidos["groq"])
        self.perguntar("Jarvis, abre o YouTube.")
        self.assertIn("https://www.youtube.com", self.abertos)
        self.assertEqual(len(self.servidor.recebidos["groq"]), pedidos)

    # 5: interrupção

    def test_05_interrompe_e_nao_fala_o_resto(self):
        self.servidor.resposta = LONGA
        self.estado("espera")
        self.ditos.clear()
        self.dizer("Jarvis, fala dos buracos negros.")
        self.estado("falando")
        time.sleep(2.5)
        self.dizer("Pode parar.")
        self.estado("ouvindo", limite=5)
        self.assertFalse(voz.ocupada())
        faladas = len(self.ditos)
        time.sleep(1.5)
        self.assertEqual(len(self.ditos), faladas)
        self.assertNotIn("tranquilo", " ".join(self.ditos))

    def test_05b_nao_se_interrompe_com_a_propria_voz(self):
        self.servidor.resposta = LONGA
        self.assertIn("tranquilo", self.perguntar("Jarvis, fala dos buracos negros."))

    def test_05c_o_nome_interrompe_e_ja_ouve_o_pedido(self):
        """Mesmo com "pare" desligado, para não reagir a outras pessoas."""
        if not self.jarvis.escuta.por_detector():
            self.skipTest("detector fora de uso")

        config.ajustes["escuta"]["interromper"] = False
        self.servidor.resposta = LONGA

        try:
            self.estado("espera")
            self.dizer("Jarvis, fala dos buracos negros.")
            self.estado("falando")
            time.sleep(2.5)
            self.ditos.clear()
            self.dizer("Hey Jarvis, quanto é sete vezes oito?",
                       "Rei, Jarvis, quanto é sete vezes oito?")
            self.assertTrue(self.esperar(lambda: "56" in " ".join(self.ditos), 10),
                            self.ditos)
            self.assertNotIn("tranquilo", " ".join(self.ditos))
        finally:
            config.ajustes["escuta"]["interromper"] = True

    # 6 e 7: ruído e silêncio

    def test_06_ruido(self):
        self.estado("espera")
        antes = WHISPER.chamadas
        SALA.ruido = 0.02
        time.sleep(3)
        self.assertEqual(painel._estado["estado"], "espera")
        self.assertEqual(WHISPER.chamadas, antes, "ruído foi tratado como voz")
        self.assertIn("Entendido", self.perguntar("Jarvis, tudo bem por aí?"))

    def test_07_silencio_prolongado(self):
        self.estado("espera")
        antes = WHISPER.chamadas, len(self.servidor.recebidos["groq"])
        time.sleep(6)
        self.assertEqual((WHISPER.chamadas, len(self.servidor.recebidos["groq"])), antes)

    # 8 a 10: falhas

    def test_08_ollama_indisponivel(self):
        config.ajustes["modo"] = "local"
        endereco, cerebro.URL_OLLAMA = cerebro.URL_OLLAMA, "http://127.0.0.1:9/api/chat"

        try:
            resposta = self.perguntar("Jarvis, o que é o tempo?")
        finally:
            cerebro.URL_OLLAMA = endereco

        self.assertIn("Ollama", resposta)
        self.assertIn("Entendido", self.perguntar("Jarvis, e agora, funciona?"))

    def test_09_microfone_desconectado(self):
        self.estado("espera")
        SALA.conectado = False
        self.estado("erro", limite=15)
        SALA.conectado = True
        self.estado("espera", limite=25)
        self.assertIn("Entendido", self.perguntar("Jarvis, voltou?"))

    def test_10_sem_internet(self):
        self.servidor.groq_ligado = False
        pedidos = len(self.servidor.recebidos["ollama"])
        self.assertIn("Entendido", self.perguntar("Jarvis, o que é o vento?"))
        self.assertEqual(len(self.servidor.recebidos["ollama"]), pedidos + 1)

    # Privacidade

    def test_10b_modo_local_nao_envia_nada(self):
        config.ajustes["modo"] = "local"
        antes = self.servidor.recebidos["voz"], len(self.servidor.recebidos["groq"])
        self.perguntar("Jarvis, o que é a chuva?")
        self.assertEqual(
            (self.servidor.recebidos["voz"], len(self.servidor.recebidos["groq"])), antes)

    def test_10c_pergunta_de_trabalho_fica_no_pc(self):
        memoria.guardar("gosto de café")
        pedidos = len(self.servidor.recebidos["groq"])
        self.perguntar("Jarvis, resuma o contrato do meu cliente.")
        self.assertEqual(len(self.servidor.recebidos["groq"]), pedidos)
        self.perguntar("Jarvis, o que é a neve?")
        self.assertNotIn("contrato", str(self.servidor.recebidos["groq"][-1]))

    # 11 a 13: uso contínuo

    def test_11_conversas_seguidas(self):
        for i in range(5):
            self.dizer(f"Jarvis, pergunta número {i + 1}, por favor.")
            self.estado("falando")
            self.estado("ouvindo", "espera")
            time.sleep(0.4)

        enviadas = self.servidor.recebidos["groq"][-1]["messages"]
        self.assertIn("número 4", str(enviadas))
        self.assertLess(len(str(enviadas)), 12000)

    def test_12_resposta_longa(self):
        self.servidor.resposta = " ".join(
            f"Esta é a frase de número {i}, senhor." for i in range(1, 11))
        resposta = self.perguntar("Jarvis, conta uma história.")
        posicoes = [resposta.index(f"número {i},") for i in range(1, 11)]
        self.assertEqual(posicoes, sorted(posicoes))

    @unittest.skipUnless(psutil, "psutil não instalado")
    def test_13_memoria_do_computador(self):
        self.estado("espera")
        processo = psutil.Process()

        for i in range(90):                   # enche o que é guardado
            voz.gerar(f"Aquecendo {i}.")

        gc.collect()
        antes = processo.memory_info().rss

        for i in range(150):
            voz.gerar(f"Frase de teste {i}.")

        gc.collect()
        self.assertLess((processo.memory_info().rss - antes) / 1024 ** 2, 60)

    def test_13b_registro_nao_guarda_conversa(self):
        self.perguntar("Jarvis, o que é melancia?")
        self.esperar(lambda: desempenho.ARQUIVO.exists(), 3)
        self.assertNotIn("melancia", desempenho.ARQUIVO.read_text(encoding="utf-8"))

    # 14: por último, porque desliga

    def test_99_desliga_durante_uma_resposta(self):
        self.servidor.resposta = LONGA
        self.estado("espera")
        self.dizer("Jarvis, fala dos buracos negros.")
        self.estado("falando")
        main.os._exit = lambda codigo: None
        self.jarvis.desligar()
        self.linha.join(3)
        self.assertFalse(self.linha.is_alive(), "o Jarvis não terminou")
        self.assertFalse(self.jarvis.escuta.microfone.ligado)


if __name__ == "__main__":
    unittest.main()
