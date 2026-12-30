# J.A.R.V.I.S.

Assistente pessoal por voz, em português, para Windows. Fica em espera até ouvir "Jarvis", entende o pedido, age no computador e responde falando.

**Versão atual:** 5.2 ([histórico de versões](CHANGELOG.md))

## O que ele faz

| Você diz "Jarvis..." | Ele faz |
|---|---|
| "abre o YouTube e o Spotify" | Abre sites, pastas e programas do Menu Iniciar |
| "pesquisa receita de bolo no YouTube" | Abre a busca |
| "quero ouvir um rock" | Abre a busca da música no YouTube |
| "me lembra de tirar o frango em 10 minutos" | Avisa por voz, se continuar aberto |
| "anota comprar ração" | Salva em `anotacoes.txt` |
| "volume 30", "pausa a música" | Controla o som |
| "que horas são?", "que dia é hoje?" | Responde na hora |
| "lembra que eu gosto de café sem açúcar" | Guarda na memória |
| "o que você sabe sobre mim?" | Conta o que guardou |
| "esquece que...", "esquece tudo" | Apaga da memória |
| "cancela o timer" | Cancela todos os timers e lembretes |
| "mostra o painel" | Abre o painel visual |
| "bloqueia a tela" | Bloqueia o Windows |
| Qualquer outra pergunta | A IA responde |
| "desligar" | Encerra o Jarvis |

Depois de cada resposta, dá para continuar por 6 segundos sem repetir "Jarvis".

## Como funciona

```
microfone -> ouvido.py -> main.py -> automacao.py -> voz.py
                                 \-> cerebro.py --/
```

| Arquivo | Função |
|---|---|
| `main.py` | Espera o chamado e coordena a conversa |
| `ouvido.py` | Grava a fala e transforma em texto |
| `cerebro.py` | Conversa com a IA e traduz pedidos em comandos |
| `nuvem.py` | Acesso ao Groq |
| `automacao.py` | Lista de ações permitidas no computador |
| `painel.py`, `painel.html` | Painel visual no navegador, só neste PC |
| `jarvis.pyw` | Liga o Jarvis sem terminal |
| `instalar.py` | Cria os ícones no Windows |
| `registro.py` | Guarda os erros em `jarvis_erros.txt` |
| `memoria.py` | Guarda e apaga fatos |
| `voz.py` | Gera a voz e aplica os efeitos |
| `config.py` | Personalidade, regras e modelo local |

A IA nunca executa nada livremente: ela só pode pedir comandos que existem em `automacao.py`.

Se o Groq falhar ou o limite acabar, o Jarvis usa o Ollama e a transcrição do próprio PC.

## Instalação

Precisa de Windows, Python 3.12, [Ollama](https://ollama.com) e uma chave do [Groq](https://console.groq.com).

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -m piper.download_voices pt_BR-faber-medium
ollama pull llama3.2:3b
```

Salve a chave do Groq como variável de ambiente do usuário, com o nome `GROQ_API_KEY`. **Nunca escreva a chave no código.**

Teste a chave e crie os ícones:

```powershell
.\.venv312\Scripts\python.exe nuvem.py
.\.venv312\Scripts\python.exe instalar.py
```

Depois, abra o Jarvis pelo ícone da Área de Trabalho ou com **Ctrl+Alt+J**. Para apagar os ícones, rode `instalar.py --remover`.

Para ver as mensagens enquanto desenvolve, rode `main.py` no terminal.

Para testar comandos digitando, sem microfone, rode `automacao.py`.

## Ajustes

| Problema | O que mudar |
|---|---|
| Não detecta sua voz | Baixe `LIMITE_SILENCIO` em `ouvido.py` |
| Continua gravando depois que você para | Suba `LIMITE_SILENCIO` |
| Corta sua fala no meio | Suba `TEMPO_SILENCIO` em `ouvido.py` para `0.8` |
| Quer mais tempo para continuar a conversa | Suba `JANELA_CONVERSA` em `main.py` |
| Quer incluir um site | Acrescente em `SITES`, em `automacao.py` |
| Quer trocar a voz | Mude `MODELO_VOZ` em `voz.py` |

O rodapé do painel mostra quantos segundos ele levou para começar a responder, contados desde que você parou de falar.

## Privacidade

- Antes de ouvir "Jarvis", o áudio é processado só no PC.
- Depois do chamado, vão para o Groq o áudio da fala, a pergunta, a conversa recente e o que está na memória.
- `memoria.json` e `anotacoes.txt` ficam só no PC e fora deste repositório.

## Próximos passos

- [ ] Resumo do dia, com clima, agenda e notícias
- [ ] Tocar música direto, sem parar na busca
- [ ] Modo Ultron, com outra voz e personalidade
- [ ] Fechar programas, com confirmação por voz
