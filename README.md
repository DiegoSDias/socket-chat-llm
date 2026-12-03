# socket-chat-llm

Requer Python 3.11+ com Tkinter e o Ollama com o modelo configurado em `config.py`.
As interfaces usam somente a biblioteca padrão do Python.

Execute em terminais separados, nesta pasta:

```powershell
python server_gui.py
python bot.py
python client.py
```

No cliente, informe o nome de exibição e um usuário de 3 a 20 caracteres,
começando por uma letra. Abra mais clientes para conectar outros participantes.
O campo de envio é único: texto comum é público, `@usuario mensagem` é privado
e `@bot pergunta` consulta o bot. A lateral seleciona apenas o histórico exibido.
Os comandos também ficam visíveis abaixo do campo. Ao digitar `/`, aparece uma
lista filtrada: `/users` atualiza os participantes e `/exit` desconecta. Use as
setas e Tab, ou clique, para preencher o comando; Enter ou Enviar executa.
Esc fecha a lista sem alterar o texto.

O botão do servidor alterna entre **Parar servidor** e **Iniciar servidor**.
Parar encerra as conexões, preservando o histórico da tela. Após iniciar novamente,
clique em **Conectar** nos clientes e execute o bot novamente.

O cliente mostra mensagens como **Enviando**, **Enviada** ou **Falhou**.
Uma tentativa com usuário já conectado é recusada sem encerrar a sessão original.
`@all` e `@server` são reservados; para enviar ao público, escreva sem menção.

Os limites ficam em `config.py`: mensagens de até 4000 caracteres, perguntas ao
bot de até 2000 e quadros JSON de até 64 KiB. A identificação tem prazo de 10
segundos. Cada usuário pode ter uma pergunta pendente; ela expira após 135
segundos, incluindo o tempo de espera. O bot mantém as últimas 20 trocas por
sessão e até 100 sessões recentes. O cliente mantém as últimas 200 mensagens
por conversa, e o servidor as últimas 2000 linhas de cada registro.

No Windows, somente uma instância do servidor pode usar o endereço configurado.
Para executar os testes: `python -m unittest discover -s tests -v`.

O certificado, a chave privada e o token do bot continuam configurados em
`config.py`. Não inclua a chave privada nem o token na entrega ou no repositório.
