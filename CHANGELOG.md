# Histórico de versões

## 5.2 (30/12/2026)

### Mais rápido
- A fala não é mais transcrita duas vezes (no PC e depois no Groq).
- O "Jarvis" é procurado enquanto você ainda está falando.
- A conexão com o Groq fica aberta entre os pedidos.
- A pausa que encerra a fala caiu de 0,8 para 0,6 segundo.
- A voz começa no primeiro trecho da resposta, sem esperar a frase toda.
- Respostas mais curtas e diretas, e frases comuns já prontas.
- Quando o limite de um modelo do Groq acaba, ele não perde tempo tentando de novo.

### Novo
- O painel mostra o tempo de cada resposta.

## 5.1 (30/12/2026)

### Novo
- Abre por ícone na Área de Trabalho, no Menu Iniciar ou com Ctrl+Alt+J, sem VS Code e sem terminal.
- Pode ligar junto com o Windows, em segundo plano.
- Botão "Desligar" no painel.
- Erros guardados em `jarvis_erros.txt`, sem registrar as falas.

### Corrigido
- Abrir o Jarvis duas vezes não liga dois ao mesmo tempo: mostra o painel do que já está aberto.
- Com o microfone desconectado, ele avisa uma vez em vez de repetir o erro sem parar.

## 5.0 (30/12/2026)

### Novo
- Painel visual que mostra quando ele espera, ouve, pensa e fala.
- O painel reage ao volume do microfone e à voz do Jarvis.
- Relógio, contagem dos timers e legenda da conversa na tela.
- Comandos "mostra o painel" e "cancela o timer".

## 4.0 (29/12/2026)

### Novo
- Cérebro no Groq, com a IA do PC como reserva.
- Entende pedidos indiretos e os traduz em comandos permitidos.
- Memória permanente: "lembra que", "o que você sabe sobre mim", "esquece que".
- Transcrição mais precisa pelo Groq depois do chamado.

## 3.0 (29/12/2026)

### Novo
- Atende pelo nome "Jarvis" e continua ouvindo por 6 segundos depois de responder.
- Abre programas, sites e pastas.
- Pesquisas, timers, lembretes, anotações, volume, mídia e bloqueio de tela.

### Corrigido
- A gravação cortava a fala em pausas curtas.
- Cliques e ruídos rápidos eram tratados como fala.
- Pausas entre as frases: a próxima é preparada enquanto a atual toca.
- Respostas longas eram cortadas.
- Números como "3.5" quebravam a frase.

## 2.0

- Conversa por voz com reconhecimento local (faster-whisper).
- IA local pelo Ollama, com o modelo llama3.2:3b.
- Voz em português com Piper e efeitos.
