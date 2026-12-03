import hmac
import re
import socket
import ssl
import threading
import time
import traceback
import uuid
from queue import Queue

from config import (
    HOST,
    PORT,
    ENCODING,
    TLS_ENABLED,
    TLS_CERT_FILE,
    TLS_KEY_FILE,
    BOT_NAME,
    BOT_SHARED_TOKEN,
    USERNAME_PATTERN,
    IDENTIFICATION_TIMEOUT,
    MAX_MESSAGE_LENGTH,
    MAX_BOT_QUESTION_LENGTH,
    BOT_REQUEST_TIMEOUT,
    MAX_PENDING_BOT_REQUESTS_PER_USER
)
from protocol import create_message, send_json, receive_json


connected_clients = {}
active_connections = set()
pending_bot_requests = {}

clients_lock = threading.Lock()
ui_events = Queue()
server_stop_event = threading.Event()

RESERVED_USERNAMES = {'server', 'all', BOT_NAME.casefold()}
MAX_PENDING_BOT_REQUESTS = 100


def create_server_tls_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    context.load_cert_chain(
        certfile=str(TLS_CERT_FILE),
        keyfile=str(TLS_KEY_FILE)
    )

    return context


def publish_event(event_type, text):
    ui_events.put((event_type, text))

    if event_type != 'status':
        print(text)


def register_client(username, display_name, connection, role='human'):
    username_key = username.casefold()

    with clients_lock:
        if username_key in connected_clients:
            return False

        connected_clients[username_key] = {
            'username': username,
            'display_name': display_name,
            'connection': connection,
            'send_lock': threading.Lock(),
            'ready': False,
            'role': role,
            'session_id': str(uuid.uuid4())
        }

    return True


def mark_client_ready(username, connection):
    with clients_lock:
        client = connected_clients.get(username.casefold())

        if client is not None and client['connection'] is connection:
            client['ready'] = True


def unregister_client(username, connection):
    username_key = username.casefold()

    with clients_lock:
        client = connected_clients.get(username_key)

        if client is None or client['connection'] is not connection:
            return False

        session_id = client['session_id']
        del connected_clients[username_key]

        # Remove requests associated with the disconnected session.
        canceled_requests = []

        for request_key, request in list(pending_bot_requests.items()):
            if request['sender_session_id'] == session_id:
                del pending_bot_requests[request_key]

            elif request['bot_session_id'] == session_id:
                canceled_requests.append(request)
                del pending_bot_requests[request_key]

    # Notify users outside the shared lock.
    for request in canceled_requests:
        error_message = create_message(
            message_type='error',
            sender='server',
            recipient=request['sender'],
            content='O bot desconectou antes de responder. Tente novamente.',
            request_id=request['request_id']
        )

        send_to_client(
            request['sender'],
            error_message,
            expected_session_id=request['sender_session_id']
        )

    return True


def list_connected_clients():
    with clients_lock:
        users = [
            {
                'username': client['username'],
                'display_name': client['display_name']
            }
            for client in connected_clients.values()
            if client['ready']
        ]

    return sorted(users, key=lambda user: user['username'].casefold())


def send_to_client(username, message, expected_session_id=None):
    with clients_lock:
        client = connected_clients.get(username.casefold())

        if client is None or not client['ready']:
            return False

        if (
            expected_session_id is not None
            and client['session_id'] != expected_session_id
        ):
            return False

        connection = client['connection']
        send_lock = client['send_lock']

    try:
        with send_lock:
            send_json(connection, message)

        return True

    except (OSError, ValueError) as error:
        publish_event(
            'event',
            f'Não foi possível enviar a mensagem para @{username}: {error}'
        )
        return False


def send_error(connection, username, description, request_id=None):
    error_message = create_message(
        message_type='error',
        sender='server',
        recipient=username,
        content=description,
        request_id=request_id
    )

    with clients_lock:
        client = connected_clients.get(username.casefold())

        is_ready = (
            client is not None
            and client['connection'] is connection
            and client['ready']
        )

        session_id = client['session_id'] if is_ready else None

    if is_ready:
        send_to_client(username, error_message, session_id)
    else:
        send_json(connection, error_message)

    publish_event(
        'event',
        f'Erro no protocolo (@{username}): {description}'
    )


def expire_bot_requests():
    now = time.monotonic()
    with clients_lock:
        expired = [request for request in pending_bot_requests.values()
                   if request['deadline'] <= now]
        for request in expired:
            del pending_bot_requests[(request['sender_session_id'], request['request_id'])]
    for request in expired:
        error = create_message(
            'error', 'server', request['sender'],
            'Tempo limite para a resposta do bot. Tente novamente.', request['request_id']
        )
        send_to_client(request['sender'], error, request['sender_session_id'])


def forward_bot_request(connection, username, display_name, message):
    expire_bot_requests()
    request_id = message['request_id']
    content = message['content']
    if len(content) > MAX_BOT_QUESTION_LENGTH:
        send_error(connection, username,
                   f'A pergunta deve ter até {MAX_BOT_QUESTION_LENGTH} caracteres.', request_id)
        return

    error_description = None
    pending_request = None

    with clients_lock:
        sender = connected_clients.get(username.casefold())
        bot = connected_clients.get(BOT_NAME.casefold())

        if (
            bot is None
            or not bot['ready']
            or bot['role'] != 'bot'
        ):
            error_description = 'O bot não está disponível no momento.'

        elif (
            sender is None
            or sender['connection'] is not connection
            or not sender['ready']
        ):
            error_description = 'Sessão do remetente inválida.'

        else:
            sender_session_id = sender['session_id']
            request_key = (sender_session_id, request_id)

            if request_key in pending_bot_requests:
                error_description = 'Esta solicitação ao bot já está pendente.'

            elif sum(request['sender_session_id'] == sender_session_id
                     for request in pending_bot_requests.values()) >= MAX_PENDING_BOT_REQUESTS_PER_USER:
                error_description = 'Aguarde a resposta da sua pergunta anterior ao bot.'

            elif len(pending_bot_requests) >= MAX_PENDING_BOT_REQUESTS:
                error_description = 'O bot está ocupado. Tente novamente mais tarde.'

            else:
                pending_request = {
                    'request_id': request_id,
                    'sender': username,
                    'sender_session_id': sender_session_id,
                    'bot_session_id': bot['session_id'],
                    'deadline': time.monotonic() + BOT_REQUEST_TIMEOUT
                }

                pending_bot_requests[request_key] = pending_request

    if error_description is not None:
        send_error(connection, username, error_description, request_id)
        return

    forwarded = create_message(
        message_type='message',
        sender=username,
        recipient=BOT_NAME,
        content={
            'display_name': display_name,
            'text': content,
            'scope': 'private',
            'sender_session_id': pending_request['sender_session_id']
        },
        request_id=request_id
    )

    if not send_to_client(
        BOT_NAME,
        forwarded,
        expected_session_id=pending_request['bot_session_id']
    ):
        with clients_lock:
            if pending_bot_requests.get(request_key) is pending_request:
                del pending_bot_requests[request_key]
                should_notify = True
            else:
                should_notify = False

        if should_notify:
            send_error(
                connection,
                username,
                'Não foi possível encaminhar a pergunta ao bot.',
                request_id
            )

        return

    publish_event(
        'message',
        f'[PERGUNTA AO BOT] {display_name} (@{username}): {content}'
    )

    confirmation = create_message(
        message_type='response',
        sender='server',
        recipient=username,
        content='Pergunta encaminhada ao bot. Aguarde a resposta.',
        request_id=request_id
    )

    send_to_client(
        username,
        confirmation,
        expected_session_id=pending_request['sender_session_id']
    )


def forward_bot_response(connection, username, display_name, message):
    expire_bot_requests()
    request_id = message['request_id']
    recipient = message['recipient']
    content = message['content']
    recipient_session_id = message.get('recipient_session_id')

    if (
        recipient.casefold() in RESERVED_USERNAMES
        or not isinstance(recipient_session_id, str)
        or not recipient_session_id
    ):
        send_error(
            connection,
            username,
            'Destinatário ou sessão da resposta do bot inválidos.',
            request_id
        )
        return

    request_key = (recipient_session_id, request_id)

    with clients_lock:
        bot = connected_clients.get(username.casefold())
        pending_request = pending_bot_requests.get(request_key)

        valid_request = (
            bot is not None
            and bot['connection'] is connection
            and bot['role'] == 'bot'
            and pending_request is not None
            and pending_request['bot_session_id'] == bot['session_id']
            and pending_request['sender'].casefold() == recipient.casefold()
        )

        if valid_request:
            del pending_bot_requests[request_key]

    if not valid_request:
        send_error(
            connection,
            username,
            'Solicitação do bot inválida, já respondida ou encerrada.',
            request_id
        )
        return

    forwarded = create_message(
        message_type='message',
        sender=username,
        recipient=pending_request['sender'],
        content={
            'display_name': display_name,
            'text': content,
            'scope': 'private'
        },
        request_id=request_id
    )

    if not send_to_client(
        pending_request['sender'],
        forwarded,
        expected_session_id=recipient_session_id
    ):
        publish_event(
            'event',
            f'Resposta do bot descartada: sessão de @{recipient} encerrada.'
        )
        return

    publish_event(
        'message',
        f'[RESPOSTA DO BOT] @{username} -> @{recipient}: {content}'
    )


def handle_chat_message(connection, username, display_name, message):
    request_id = message['request_id']
    recipient = message.get('recipient')
    content = message.get('content')

    if not isinstance(recipient, str) or not recipient.strip():
        send_error(connection, username, 'Destinatário inválido.', request_id)
        return

    recipient = recipient.strip()

    if not isinstance(content, str) or not content.strip():
        send_error(
            connection, username, 'A mensagem não pode ser vazia.', request_id
        )
        return

    if len(content) > MAX_MESSAGE_LENGTH:
        send_error(connection, username,
                   f'A mensagem deve ter até {MAX_MESSAGE_LENGTH} caracteres.', request_id)
        return

    # Bot replies must match a pending request and a specific user session.
    if username.casefold() == BOT_NAME.casefold():
        forward_bot_response(connection, username, display_name, message)
        return

    if recipient.casefold() == BOT_NAME.casefold():
        forward_bot_request(connection, username, display_name, message)
        return

    if recipient.casefold() == 'all':
        with clients_lock:
            recipients = [
                (client['username'], client['session_id'])
                for key, client in connected_clients.items()
                if (
                    key != username.casefold()
                    and client['ready']
                    and client['role'] == 'human'
                )
            ]

        forwarded = create_message(
            message_type='message',
            sender=username,
            recipient='all',
            content={
                'display_name': display_name,
                'text': content,
                'scope': 'public'
            },
            request_id=request_id
        )

        delivered = 0

        for target, session_id in recipients:
            if send_to_client(target, forwarded, session_id):
                delivered += 1

        status = f'Mensagem pública enviada para {delivered} usuário(s).'

        publish_event(
            'message',
            f'[PÚBLICO] {display_name} (@{username}) -> '
            f'todos ({delivered}): {content}'
        )

    else:
        with clients_lock:
            target = connected_clients.get(recipient.casefold())

            target_session_id = (
                target['session_id']
                if target is not None and target['ready']
                else None
            )

        forwarded = create_message(
            message_type='message',
            sender=username,
            recipient=recipient,
            content={
                'display_name': display_name,
                'text': content,
                'scope': 'private'
            },
            request_id=request_id
        )

        if target_session_id is None or not send_to_client(
            recipient, forwarded, expected_session_id=target_session_id
        ):
            send_error(
                connection,
                username,
                f'Usuário @{recipient} não está disponível.',
                request_id
            )
            return

        status = f'Mensagem privada enviada para @{recipient}.'

        publish_event(
            'message',
            f'[PRIVADO] {display_name} (@{username}) -> @{recipient}: {content}'
        )

    response = create_message(
        message_type='response',
        sender='server',
        recipient=username,
        content=status,
        request_id=request_id
    )

    send_to_client(username, response)


def handle_client(connection, address):
    username = None

    try:
        with connection:
            connection.settimeout(IDENTIFICATION_TIMEOUT)
            if isinstance(connection, ssl.SSLSocket):
                connection.do_handshake()

                publish_event(
                    'event',
                    f'TLS estabelecido com {address}: '
                    f'{connection.version()} - {connection.cipher()[0]}'
                )

            thread_name = threading.current_thread().name

            publish_event(
                'event',
                f'Cliente conectado: {address} ({thread_name})'
            )

            with connection.makefile('r', encoding=ENCODING) as reader:
                identification = receive_json(reader)

                if identification is None:
                    publish_event(
                        'event',
                        f'Cliente {address} desconectou antes da identificação.'
                    )
                    return

                if not isinstance(identification, dict):
                    send_error(
                        connection, 'unknown',
                        'Formato de identificação inválido.'
                    )
                    return

                request_id = identification.get('request_id')

                if not isinstance(request_id, str) or not request_id:
                    publish_event('event', f'ID de identificação inválido: {address}')
                    return

                if identification.get('message_type') != 'identification':
                    send_error(
                        connection, 'unknown',
                        'Identificação é obrigatória.', request_id
                    )
                    return

                requested_username = identification.get('sender')
                content = identification.get('content')

                if (
                    not isinstance(requested_username, str)
                    or not re.fullmatch(
                        USERNAME_PATTERN,
                        requested_username.strip()
                    )
                ):
                    send_error(
                        connection, 'unknown',
                        'Nome de usuário inválido.', request_id
                    )
                    return

                requested_username = requested_username.strip()
                username_key = requested_username.casefold()

                if not isinstance(content, dict):
                    send_error(
                        connection, 'unknown',
                        'Conteúdo de identificação inválido.', request_id
                    )
                    return

                role = content.get('role')

                if username_key == BOT_NAME.casefold():
                    token = content.get('token')

                    if not isinstance(connection, ssl.SSLSocket):
                        send_error(
                            connection, 'unknown',
                            'O bot precisa utilizar uma conexão TLS.', request_id
                        )
                        return

                    if (
                        role != 'bot'
                        or requested_username != BOT_NAME
                        or not BOT_SHARED_TOKEN
                        or not isinstance(token, str)
                        or not hmac.compare_digest(
                            token.encode('utf-8'),
                            BOT_SHARED_TOKEN.encode('utf-8')
                        )
                    ):
                        send_error(
                            connection, 'unknown',
                            'Falha na autenticação do bot.', request_id
                        )
                        return

                elif username_key in RESERVED_USERNAMES or role != 'human':
                    send_error(
                        connection, 'unknown',
                        'Nome de usuário reservado ou função inválida.', request_id
                    )
                    return

                display_name = content.get('display_name')

                if not isinstance(display_name, str):
                    send_error(
                        connection, 'unknown',
                        'Nome de exibição inválido.', request_id
                    )
                    return

                display_name = display_name.strip()

                if not (1 <= len(display_name) <= 60):
                    send_error(
                        connection, 'unknown',
                        'Tamanho do nome de exibição inválido.', request_id
                    )
                    return

                if not register_client(
                    requested_username, display_name, connection, role
                ):
                    send_error(
                        connection, requested_username,
                        'Nome de usuário já está em uso.', request_id
                    )
                    return

                username = requested_username

                confirmation = create_message(
                    message_type='confirmation',
                    sender='server',
                    recipient=username,
                    content=f'Bem-vindo(a), {display_name} (@{username})!',
                    request_id=request_id
                )

                send_json(connection, confirmation)
                connection.settimeout(None)
                mark_client_ready(username, connection)

                participant_type = 'Bot' if role == 'bot' else 'Usuário'

                publish_event(
                    'event',
                    f'{participant_type} conectado: {display_name} (@{username})'
                )

                while not server_stop_event.is_set():
                    message = receive_json(reader)

                    if message is None:
                        publish_event('event', f'@{username} desconectou.')
                        break

                    if not isinstance(message, dict):
                        send_error(
                            connection, username, 'Formato da mensagem inválido.'
                        )
                        continue

                    request_id = message.get('request_id')

                    if not isinstance(request_id, str) or not request_id:
                        send_error(
                            connection, username, 'ID da requisição inválido.'
                        )
                        continue

                    if message.get('sender') != username:
                        send_error(
                            connection, username, 'Remetente inválido.', request_id
                        )
                        continue

                    message_type = message.get('message_type')

                    if message_type == 'disconnection':
                        publish_event(
                            'event',
                            f'@{username} solicitou a desconexão.'
                        )
                        break

                    if message_type == 'list_users':
                        response = create_message(
                            message_type='users',
                            sender='server',
                            recipient=username,
                            content=list_connected_clients(),
                            request_id=request_id
                        )

                        send_to_client(username, response)

                    elif message_type == 'message':
                        handle_chat_message(
                            connection, username, display_name, message
                        )

                    else:
                        send_error(
                            connection, username,
                            'Tipo de mensagem inválido.', request_id
                        )

    except TimeoutError:
        if not server_stop_event.is_set():
            publish_event('event', f'Tempo limite para identificar o cliente {address}.')
    except (OSError, ValueError, KeyError, AttributeError) as error:
        if not server_stop_event.is_set():
            publish_event(
                'event',
                f'Erro de comunicação com {address}: '
                f'{type(error).__name__}: {error}'
            )

            traceback.print_exc()

    finally:
        if username is not None and unregister_client(username, connection):
            publish_event('event', f'Cliente removido: @{username}')

        with clients_lock:
            active_connections.discard(connection)


def stop_server():
    server_stop_event.set()

    with clients_lock:
        connections = list(active_connections)

    for connection in connections:
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        # makefile() keeps the descriptor open; release it to interrupt reads.
        try:
            socket.close(connection.detach())
        except OSError:
            pass


def start_server():
    server_stop_event.clear()
    client_threads = []

    try:
        tls_context = (
            create_server_tls_context()
            if TLS_ENABLED
            else None
        )

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((HOST, PORT))
            server.listen()
            server.settimeout(0.5)

            publish_event('status', 'Rodando')

            mode = 'TLS habilitado' if TLS_ENABLED else 'TCP simples'

            publish_event(
                'event',
                f'Servidor iniciado em {HOST}:{PORT} ({mode})'
            )

            while not server_stop_event.is_set():
                expire_bot_requests()
                try:
                    connection, address = server.accept()

                except socket.timeout:
                    continue

                try:
                    if tls_context is not None:
                        connection = tls_context.wrap_socket(
                            connection,
                            server_side=True,
                            do_handshake_on_connect=False
                        )

                except OSError as error:
                    connection.close()

                    publish_event(
                        'event',
                        f'Falha na configuração do TLS para {address}: {error}'
                    )
                    continue

                with clients_lock:
                    if server_stop_event.is_set():
                        connection.close()
                        break

                    active_connections.add(connection)

                client_thread = threading.Thread(
                    target=handle_client,
                    args=(connection, address),
                    name=f'client-{address[1]}',
                    daemon=True
                )

                client_thread.start()
                client_threads.append(client_thread)

    except OSError as error:
        publish_event('event', f'Erro no servidor: {error}')

    finally:
        stop_server()
        # Finish old sessions before allowing another start in the same window.
        for client_thread in client_threads:
            client_thread.join()
        publish_event('status', 'Parou')
        publish_event('event', 'Servidor parou.')


if __name__ == '__main__':
    try:
        start_server()

    except KeyboardInterrupt:
        print('\nServidor foi interrompido.')
