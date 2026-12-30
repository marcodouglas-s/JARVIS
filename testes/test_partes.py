"""Testes rápidos das peças que não dependem de som."""

import json
import unittest

from unittest import mock

from apoio import isolar

PASTA = isolar()

import automacao
import config
import memoria
import texto

from personalidade import frase, instrucoes


class Texto(unittest.TestCase):

    def dividir(self, conteudo):
        """Simula a chegada letra por letra."""
        partes, resto = [], ""

        for letra in conteudo:
            resto += letra
            parte, resto = texto.separar_frase(resto, not partes)
            if parte:
                partes.append(parte)

        return partes + ([resto.strip()] if resto.strip() else [])

    def test_nao_corta_abreviacoes_numeros_e_datas(self):
        self.assertEqual(
            self.dividir("O Dr. Silva pagou 3.5 mil em 12.05.2020. Certo?"),
            ["O Dr. Silva pagou 3.5 mil em 12.05.2020.", "Certo?"])
        self.assertEqual(
            self.dividir("Foi em 1998. Depois mudou."),
            ["Foi em 1998.", "Depois mudou."])
        self.assertEqual(
            self.dividir("Compre pão, leite, etc. Depois volte."),
            ["Compre pão, leite, etc.", "Depois volte."])

    def test_primeiro_trecho_sai_cedo(self):
        primeira = self.dividir(
            "Um buraco negro é uma região do espaço onde nem a luz escapa.")[0]
        self.assertEqual(primeira, "Um buraco negro é uma região do espaço,")

    def test_limpa_o_que_nao_deve_ser_lido(self):
        self.assertEqual(
            texto.limpar_para_fala("**Oi** 😀 veja https://www.g1.com/a?b=1. R$ 3,50"),
            "Oi veja g1.com. 3 reais e 50 centavos")

    def test_interrupcoes(self):
        for ordem in ("Pare.", "Chega.", "Silêncio!", "Pode parar.", "Espere.",
                      "Deixa pra lá.", "Não, espera aí"):
            self.assertTrue(texto.eh_interrupcao(ordem), ordem)

        for conversa in ("Para que serve isso?", "Espero que sim",
                         "Parar de fumar é bom?", "Para o timer"):
            self.assertFalse(texto.eh_interrupcao(conversa), conversa)

    def test_percebe_frase_pela_metade(self):
        self.assertTrue(texto.parece_incompleta("Abre o"))
        self.assertFalse(texto.parece_incompleta("Que horas são?"))


class Comandos(unittest.TestCase):

    def nome(self, conteudo):
        comando = automacao.interpretar(conteudo)
        return comando and comando.nome

    def test_reconhece_sem_ia(self):
        for conteudo, nome in {
            "Que horas são?": "hora", "Que dia é hoje?": "data",
            "Abra a calculadora.": "abrir", "Abra o navegador.": "abrir",
            "Aumente o volume.": "volume", "Pause a música.": "pausar",
            "Qual é o uso da memória RAM?": "uso",
            "Qual é o uso do processador?": "uso",
            "Me lembra de tomar água em 10 minutos": "timer",
        }.items():
            self.assertEqual(self.nome(conteudo), nome, conteudo)

    def test_deixa_conversa_para_a_ia(self):
        for conteudo in ("Como abrir uma empresa?", "Eu mudo de ideia toda hora",
                         "Como funciona a memória RAM?", "Que horas são em Tóquio?",
                         "Quanto custa um carro?"):
            self.assertIsNone(automacao.interpretar(conteudo), conteudo)

    def test_contas(self):
        for conta, resultado in {
            "Quanto é sete vezes oito?": "56", "Quanto é 15% de 1.500?": "225",
            "Quanto é dois mais dois vezes três?": "8", "Quanto é 2,5 + 1?": "3,5",
        }.items():
            self.assertTrue(automacao.executar(conta).startswith(resultado), conta)

    def test_conta_nao_executa_codigo(self):
        for conta in ("Quanto é __import__('os')?", "Quanto é 9**9**9?"):
            self.assertIsNone(automacao.interpretar(conta), conta)

    def test_apagar_tudo_pede_confirmacao_e_a_ia_nao_confirma(self):
        memoria.guardar("gosto de café")
        automacao.executar("esquece tudo")
        self.assertEqual(len(memoria.listar()), 1)
        self.assertIsNone(automacao.executar("sim", da_ia=True))
        self.assertEqual(len(memoria.listar()), 1)
        automacao.executar("sim")
        self.assertEqual(memoria.listar(), [])


class Memoria(unittest.TestCase):

    def setUp(self):
        memoria.apagar_tudo()

    def test_migra_o_formato_antigo_sem_perder_nada(self):
        memoria.ARQUIVO.write_text(json.dumps(["gosto de café", "a Avinor abre às 7"]))
        fatos = memoria.listar()
        self.assertEqual([f["texto"] for f in fatos],
                         ["gosto de café", "a Avinor abre às 7"])
        self.assertEqual([f["tipo"] for f in fatos], ["pessoal", "trabalho"])
        self.assertTrue(memoria.ARQUIVO.with_name("memoria.antiga.json").exists())

    def test_trabalho_nao_vai_para_a_nuvem(self):
        memoria.guardar("meu cliente paga no dia 5")
        self.assertEqual(memoria.relevantes("quando meu cliente paga?", False), [])
        self.assertEqual(len(memoria.relevantes("quando meu cliente paga?", True)), 1)

    def test_so_traz_o_que_interessa(self):
        memoria.guardar("gosto de café sem açúcar")
        memoria.guardar("viajei para Lisboa em 2019")
        self.assertEqual(memoria.relevantes("qual a capital de Portugal, Lisboa?", False),
                         ["viajei para Lisboa em 2019"])

    def test_conversa_tem_limite(self):
        conversa = memoria.Conversa()

        for i in range(200):
            conversa.acrescentar(f"pergunta {i}", "resposta " * 20)

        self.assertLessEqual(len(conversa.mensagens(False)), 2 * conversa.MAX_TROCAS)

    def test_conversa_do_modo_local_nao_vaza_depois(self):
        conversa = memoria.Conversa()
        conversa.acrescentar("segredo", "ok", so_local=True)
        self.assertEqual(conversa.mensagens(para_nuvem=True), [])


class Ajustes(unittest.TestCase):

    def test_valores_iniciais_da_personalidade(self):
        self.assertEqual(config.PADRAO["personalidade"], {
            "elegancia": 100, "inteligencia": 100, "formalidade": 90,
            "objetividade": 90, "sarcasmo": 65, "humor": 55, "proatividade": 60})
        self.assertEqual(config.PADRAO["voz"]["perfil"], "cinematografico")

    def test_personalidade_muda_as_instrucoes(self):
        antes = instrucoes(True)

        with mock.patch.dict(config.ajustes["personalidade"], sarcasmo=0):
            depois = instrucoes(True)

        self.assertNotEqual(antes, depois)
        self.assertIn("Sarcasmo 0/100: nenhum", depois)

    def test_arquivo_com_defeito_volta_ao_padrao(self):
        config.ARQUIVO_AJUSTES.write_text("{ quebrado")
        self.assertEqual(config._ler(), config.PADRAO)
        config.ARQUIVO_AJUSTES.write_text('{"modo": 5, "voz": {"perfil": "executivo"}}')
        lido = config._ler()
        self.assertEqual((lido["modo"], lido["voz"]["perfil"]), ("nuvem", "executivo"))

    def test_limites_da_voz(self):
        config.mudar_voz("tom", -50)
        self.assertEqual(config.perfil_de_voz()["tom"], -6)
        config.restaurar_voz()

    def test_frases_nao_se_repetem_em_seguida(self):
        ditas = [frase("feito") for _ in range(30)]
        self.assertTrue(all(a != b for a, b in zip(ditas, ditas[1:])))


if __name__ == "__main__":
    unittest.main()
