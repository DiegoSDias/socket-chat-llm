import re
import socket
import threading
import ssl
import traceback
from queue import Queue

from config import HOST, PORT, ENCODING, TLS_ENABLED, TLS_CERT_FILE, TLS_KEY_FILE
from protocol import create_message, send_json, receive_json


connected_clients = {}
active_connections = set()

clients_lock = threading.Lock()
ui_events = Queue()
server_stop_event = threading.Event()

RESERVED_USERNAMES = {'server', 'bot'}
USERNAME_PATTERN = r'[A-Za-z][A-Za-z0-9_]{2,19}'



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


def register_client(username, display_name, connection):
    username_key = username.casefold()
    
    with clients_lock:
        if username_key in connected_clients:
            return False
        
        connected_clients[username_key] = {
            'username': username,
            'display_name': display_name,
            'connection': connection,
            'send_lock': threading.Lock(),
            'ready': False
        }
        
    return True


def mark_client_ready(username, connection):
    with clients_lock:
        client = connected_clients.get(username.casefold())
        
        if client is not None and client['connection'] is connection:
            client['ready'] = True


def unregister_client(username, connection): 
    with clients_lock:
        username_key = username.casefold()
        client_data = connected_clients.get(username_key)
        
        if client_data is not None and client_data['connection'] is connection:
            del connected_clients[username_key]
            return True
        
    return False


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


def send_to_client(username, message):
    with clients_lock:
        client = connected_clients.get(username.casefold())
        
        if client is None or not client['ready']:
            return False
        
        connection = client['connection']
        send_lock = client['send_lock']
        
    try:
        with send_lock:
            send_json(connection, message)
        
        return True
    
    except OSError as error:
        publish_event(
            'event',
            f'Não foi possivel enviar mensagem para @{username}: {error}'
        )
        return False


def send_error(connection, username, description, request_id=None):
    error_message = create_message(
        message_type = 'error',
        sender = 'server',
        recipient = username,
        content = description,
        request_id = request_id
    )
    
    with clients_lock:
        client = (
            connected_clients.get(username.casefold())
            if isinstance(username, str)
            else None
        )
    
    is_ready = (
        client is not None
        and client['connection'] is connection
        and client['ready']
    )
    
    if is_ready:
        send_to_client(username, error_message)
    else:
        send_json(connection, error_message)
        
    publish_event(
        'event',
        f'Erro no protocolo (@{username}): {description}'
    )


def handle_chat_message(connection, username, display_name, message):
    request_id = message['request_id']
    recipient = message['recipient']
    content = message['content']
    
    if not isinstance(recipient, str) or not recipient:
        send_error(connection, username, 'Destinatário inválido.', request_id)
        return
    
    if not isinstance(content, str) or not content.strip():
        send_error(connection, username, 'Mensagem não pode ser vazia.', request_id)
        return
    
    if recipient == 'all':
        with clients_lock:
            recipient = [
                client['username']
                for key, client in connected_clients.items()
                if key != username.casefold() and client['ready']
            ]
        
        delivered = 0
        
        for target in recipient:
            forwarded = create_message(
                message_type = 'message',
                sender = username,
                recipient = 'all',
                content = {
                    'display_name': display_name,
                    'text': content,
                    'scope': 'public'
                },
                request_id = request_id
            )
            
            if send_to_client(target, forwarded):
                delivered += 1
        
        status = f'Mensagens públicas enviadas para {delivered} usuários.'
        
        publish_event(
            'message',
            f'[PUBLICO] {display_name} (@{username} -> todos ({delivered}): {content})'
        )
    else:
        forwarded = create_message(
            message_type = 'message',
            sender = username,
            recipient = recipient,
            content = {
                'display_name': display_name,
                'text': content,
                'scope': 'private'
            },
            request_id = request_id
        )
        
        if not send_to_client(recipient, forwarded):
            send_error(
                connection,
                username,
                f'Usuário @{recipient} não está disponível',
                request_id
            )
            return
        
        status = f'Mensagem privada enviada para @{recipient}.'
        
        publish_event(
            'message',
            f'[PRIVADO] {display_name} (@{username} -> @{recipient}): {content})'
        )
        
    response = create_message(
        message_type = 'response',
        sender = 'server',
        recipient = username,
        content = status,
        request_id = request_id
    )
        
    send_to_client(username, response)
 

def handle_client(connection, address):
    username = None
    
    try:
        with connection:
            if isinstance(connection, ssl.SSLSocket):
                connection.settimeout(10)

                connection.do_handshake()

                connection.settimeout(None)

                publish_event(
                    'event',
                    f'TLS estabelecido com {address}: '
                    f'{connection.version()} - '
                    f'{connection.cipher()[0]}'
                )
            
            thread_name = threading.current_thread().name

            publish_event(
                'event', 
                f'Cliente conectado: {address} - ({thread_name})'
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
                    send_error(connection, 'unknown', 'Formato de identificação inválido.')
                    return
                
                request_id = identification.get('request_id')
                
                if not isinstance(request_id, str) or not request_id:
                    return
                
                if identification.get('message_type') != 'identification':
                    send_error(connection, 'unknown', 'Identificação é obrigatória.', request_id)
                    return
                
                username = identification.get('sender', '')
                content = identification.get('content', '')
                
                if (
                    not isinstance(username, str)
                    or not re.fullmatch(
                        USERNAME_PATTERN,
                        username.strip()
                    )
                ):
                    send_error(connection, 'unknown', 'Nome de usuário inválido', request_id)
                    return
                
                username = username.strip()
                
                if username.casefold() in RESERVED_USERNAMES:
                    send_error(connection, 'unknown', 'Nome de usuário reservado.', request_id)
                    return
                
                if not isinstance(content, dict):
                    send_error(connection, 'unknown', 'Conteúdo de identificação inválido.', request_id)
                    return
                
                if content.get('role') != 'human':
                    send_error(connection, 'unknown', 'Função do participante inválida.', request_id)
                    return
                
                display_name = content.get('display_name')
                
                if not isinstance(display_name, str):
                    send_error(connection, 'unknown', 'Nome inválido.', request_id)
                    return
                
                display_name = display_name.strip()
                
                if not display_name or not (1 <= len(display_name) <= 60):
                    send_error(connection, 'unknown', 'Tamanho do nome inválido.', request_id)
                    return
                
                if not register_client(username, display_name, connection):
                    send_error(connection, username, 'Nome de usuário está em uso.', request_id)
                    return
                
                confirmation = create_message(
                    message_type = 'confirmation',
                    sender = 'server',
                    recipient = username,
                    content = f'Bem vindo, {display_name} (@{username})!',
                    request_id = request_id,
                )
                
                send_json(connection, confirmation)
                mark_client_ready(username, connection)
                
                publish_event(
                    'event', 
                    f'Usuário conectado: {display_name} (@{username})'
                )
                
                while not server_stop_event.is_set():
                    message = receive_json(reader)
                    
                    if message is None:
                        publish_event(
                            'event', 
                            f'{username} solicitou o disconectou'
                        )
                        break
                    
                    if not isinstance(message, dict):
                        send_error(connection, username, 'Formato da mensagem inválida.')
                        continue
                    
                    request_id = message.get('request_id')
                    
                    if not isinstance(request_id, str) or not request_id:
                        send_error(connection, username, 'ID da requisição inválida.')
                        continue
                    
                    if message.get('sender') != username:
                        send_error(connection, username, 'Invalid sender.', request_id)
                        continue
                    
                    message_type = message.get('message_type')
                    
                    if message_type == 'disconnection':
                        publish_event(
                            'event', 
                            f'{username} solicitou o desligamento'
                        )
                        break
                    
                    if message_type == 'list_users':
                        response = create_message(
                            message_type = 'users',
                            sender = 'server',
                            recipient = username,
                            content = list_connected_clients(),
                            request_id = request_id
                        )
                        
                        send_to_client(username, response)
                    
                    elif message_type == 'message':
                        handle_chat_message(
                            connection,
                            username,
                            display_name,
                            message
                        )
                    else:
                        send_error(
                            connection, 
                            username, 
                            'Mensagem inválida', 
                            request_id
                        )
                      
    except (OSError, ValueError, KeyError, AttributeError) as error:
        publish_event(
            'event',
            f'Erro de comunicação com {address}: '
            f'{type(error).__name__}: {error}'
        )

        traceback.print_exc()
        
    finally:
        if username is not None:
            if unregister_client(username, connection):
                publish_event(
                    'event', f'Cliente removido: @{username}'
                )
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
    
      
def start_server():
    server_stop_event.clear()
    
    try:
        tls_context = (
            create_server_tls_context()
            if TLS_ENABLED
            else None
        )
        
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            
            server.bind((HOST, PORT))
            server.listen()
            server.settimeout(0.5)
            
            publish_event('status', 'Rodando')
            
            mode = 'TLS habilitado' if TLS_ENABLED else 'TCP simples'
            
            publish_event(
                'event', 
                f'Servidor iniciou em {HOST}:{PORT} ({mode})'
            )
            
            while not server_stop_event.is_set():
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
                    active_connections.add(connection)
                    
                    client_thread = threading.Thread(
                        target = handle_client,
                        args = (connection, address),
                        name = f'client-{address[1]}',
                        daemon = True
                    )

                    client_thread.start()
                    
    except OSError as error:
        publish_event(
            'event',
            f'Erro no servidor: {error}'
        )
    
    finally:
        stop_server()
        publish_event('status', 'Parou')
        publish_event('event', 'Servidor parou')

          
if __name__ == '__main__':
    try:
        start_server()
    except KeyboardInterrupt:
        print('\nServidor foi interrompido.')