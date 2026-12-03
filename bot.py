
import json
import socket
import ssl
import urllib.error
import urllib.request

from config import (
    HOST,
    PORT,
    ENCODING,
    TLS_ENABLED,
    TLS_CERT_FILE,
    BOT_NAME,
    BOT_DISPLAY_NAME,
    BOT_SHARED_TOKEN,
    OLLAMA_API_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
    BOT_HISTORY_LIMIT,
    BOT_SESSION_HISTORY_LIMIT,
    MAX_BOT_QUESTION_LENGTH
)

from protocol import create_message, send_json, receive_json


conversation_history = {}


def ask_ollama(history_key, question):
    previous_messages = conversation_history.get(
        history_key, []
    )

    messages = [
        {
            'role': 'system',
            'content': (
                'You are a helpful assistant in a university '
                'chat application. Answer clearly and concisely '
                'in the same language as the user.'
            )
        },
        *previous_messages,
        {
            'role': 'user',
            'content': question
        }
    ]

    payload = {
        'model': OLLAMA_MODEL,
        'messages': messages,
        'stream': False,
        'think': False,
        'options': {
            'num_predict': 256
        }
    }

    request = urllib.request.Request(
        url=OLLAMA_API_URL,
        data=json.dumps(
            payload,
            ensure_ascii=False
        ).encode('utf-8'),
        headers={
            'Content-Type': 'application/json'
        },
        method='POST'
    )

    with urllib.request.urlopen(
        request,
        timeout=OLLAMA_TIMEOUT
    ) as response:

        data = json.load(response)

    if not isinstance(data, dict) or not isinstance(data.get('message'), dict):
        raise ValueError('O Ollama retornou uma resposta inválida.')
    answer = data['message'].get('content', '')

    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('O Ollama retornou uma resposta vazia.')

    answer = answer.strip()

    updated_history = [
        *previous_messages,
        {'role': 'user', 'content': question},
        {'role': 'assistant', 'content': answer}
    ]

    conversation_history.pop(history_key, None)
    if BOT_HISTORY_LIMIT is None:
        conversation_history[history_key] = updated_history
    else:
        conversation_history[history_key] = updated_history[
            -(BOT_HISTORY_LIMIT * 2):
        ]
    while len(conversation_history) > BOT_SESSION_HISTORY_LIMIT:
        del conversation_history[next(iter(conversation_history))]
    return answer


def identify_bot(connection, reader):
    identification = create_message(
        message_type='identification',
        sender=BOT_NAME,
        recipient='server',
        content={
            'display_name': BOT_DISPLAY_NAME,
            'role': 'bot',
            'token': BOT_SHARED_TOKEN
        }
    )

    send_json(connection, identification)

    response = receive_json(reader)

    if not isinstance(response, dict):
        raise ConnectionError('Resposta do servidor inválida.')

    if response.get('request_id') != identification['request_id']:
        raise ValueError('ID da solicitação de identificação incompatível.')

    if response.get('message_type') != 'confirmation':
        raise ValueError(
            f"Identificação do bot rejeitada: {response.get('content')}"
        )

    print(response.get('content'))


def process_bot_message(connection, message):
    if message.get('message_type') != 'message':
        return

    content = message.get('content')

    if not isinstance(content, dict):
        return

    recipient = message.get('recipient')

    if not isinstance(recipient, str):
        return

    if recipient.casefold() != BOT_NAME:
        return

    if content.get('scope') != 'private':
        return

    sender = message.get('sender')
    question = content.get('text')
    session_id = content.get('sender_session_id')
    request_id = message.get('request_id')

    if (
        not isinstance(sender, str)
        or not isinstance(question, str)
        or not isinstance(session_id, str)
        or not session_id
        or not isinstance(request_id, str)
    ):
        return

    history_key = (sender.casefold(), session_id)

    if not question.strip():
        answer = 'Por favor, envie uma pergunta válida.'

    elif len(question) > MAX_BOT_QUESTION_LENGTH:
        answer = f'Sua pergunta excede o limite de {MAX_BOT_QUESTION_LENGTH} caracteres.'

    else:
        print(f'Processando solicitação de @{sender}: {request_id}')

        try:
            answer = ask_ollama(history_key, question)

        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError
        ) as error:
            print(f'Falha na solicitação ao Ollama: {error}')

            answer = (
                'Não foi possível processar sua pergunta no momento. '
                'Por favor, tente novamente mais tarde.'
            )

    response = create_message(
        message_type='message',
        sender=BOT_NAME,
        recipient=sender,
        content=answer,
        request_id=request_id
    )

    response['recipient_session_id'] = session_id

    send_json(connection, response)

    print(f'Resposta enviada para @{sender}: {request_id}')


def start_bot():
    if not BOT_SHARED_TOKEN:
        raise ValueError('Credencial de autenticação do bot não encontrada.')

    with socket.create_connection(
        (HOST, PORT),
        timeout=10
    ) as tcp_connection:

        if TLS_ENABLED:
            context = ssl.create_default_context(
                cafile=str(TLS_CERT_FILE)
            )

            context.minimum_version = ssl.TLSVersion.TLSv1_2

            connection = context.wrap_socket(
                tcp_connection,
                server_hostname=HOST
            )

        else:
            connection = tcp_connection

        with connection:
            connection.settimeout(None)

            if TLS_ENABLED:
                print(
                    f'Conexão TLS estabelecida: {connection.version()}'
                )

            with connection.makefile(
                'r',
                encoding=ENCODING
            ) as reader:

                identify_bot(connection, reader)

                print('Bot pronto para receber mensagens.')

                while True:
                    message = receive_json(reader)

                    if message is None:
                        print('Servidor desconectado.')
                        break

                    if not isinstance(message, dict):
                        continue

                    process_bot_message(connection, message)


if __name__ == '__main__':
    try:
        start_bot()

    except KeyboardInterrupt:
        print('\nBot foi interrompido.')

    except (OSError, ValueError, ssl.SSLError) as error:
        print(f'Erro no bot: {type(error).__name__}: {error}')
