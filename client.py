import socket
import threading
import ssl
import re

from config import (
    HOST, PORT, ENCODING, TLS_ENABLED, TLS_CERT_FILE, BOT_NAME,
    USERNAME_PATTERN, MAX_MESSAGE_LENGTH, MAX_BOT_QUESTION_LENGTH
)
from protocol import create_message, send_json, receive_json


def connect_to_server():
    connection = socket.create_connection((HOST, PORT), timeout=10)

    try:
        if TLS_ENABLED:
            context = ssl.create_default_context(cafile=str(TLS_CERT_FILE))
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            connection = context.wrap_socket(connection, server_hostname=HOST)
        return connection
    except Exception:
        connection.close()
        raise


def prepare_message(username, content):
    content = content.strip()
    if not content:
        raise ValueError('Digite uma mensagem.')
    if content.lower() in ('/exit', '/users'):
        message_type = 'disconnection' if content.lower() == '/exit' else 'list_users'
        return create_message(message_type, username, 'server', '')
    if content.startswith('/'):
        raise ValueError('Comando desconhecido.')
    if content.startswith('@'):
        parts = content.split(maxsplit=1)
        if len(parts) != 2 or len(parts[0]) == 1:
            raise ValueError('Use: @nome_usuario mensagem')
        recipient, text = parts[0][1:], parts[1].strip()
        if recipient.casefold() == 'all':
            raise ValueError('Para enviar ao público, escreva a mensagem sem @all.')
        if recipient.casefold() == 'server':
            raise ValueError('O destinatário @server é reservado.')
        if not re.fullmatch(USERNAME_PATTERN, recipient):
            raise ValueError('Nome de destinatário inválido.')
    else:
        recipient, text = 'all', content
    limit = MAX_BOT_QUESTION_LENGTH if recipient.casefold() == BOT_NAME.casefold() else MAX_MESSAGE_LENGTH
    if len(text) > limit:
        raise ValueError(f'A mensagem deve ter até {limit} caracteres.')
    return create_message('message', username, recipient, text)


def identify_client(connection, reader, display_name=None, username=None):
    if display_name is None:
        display_name = input('Informe seu nome de exibição: ').strip()
        while not display_name:
            display_name = input('Informe um nome de exibição válido: ').strip()
    if username is None:
        username = input('Informe seu nome de usuário: ').strip()
        while not username:
            username = input('Informe um nome de usuário válido: ').strip()
    display_name, username = display_name.strip(), username.strip()
    if not display_name or not username:
        raise ValueError('Informe o nome de exibição e o nome de usuário.')


    identification = create_message(
        message_type="identification",
        sender=username,
        recipient="server",
        content={
            'display_name': display_name,
            'role': 'human'
        },
    )

    send_json(connection, identification)

    response = receive_json(reader)

    if response is None:
        raise ConnectionError("Servidor disconectado.")

    if not isinstance(response, dict):
        raise ValueError('Resposta do servidor inválida.')
    
    if response.get("request_id") != identification["request_id"]:
        raise ValueError("ID de identificação inválido")
    
    message_type = response.get("message_type")
    
    if message_type == "error":
        raise ValueError(response.get('content', "Identificação rejeitada."))
    
    if message_type != "confirmation":
        raise ValueError("Resposta de identificação inválida.")

    print(response["content"])

    return username


def receive_messages(reader, stop_event):
    try:
        while not stop_event.is_set():
            message = receive_json(reader)
            
            if message is None:
                if not stop_event.is_set():
                    print('Servidor disconectou.')
                break
            
            if not isinstance(message, dict):
                print('Mensagem recebida inválida.')
                continue
            
            message_type = message.get('message_type')
            content = message.get('content', '')
            
            if message_type == 'message':
                if not isinstance(content, dict):
                    print('\nMensagem do chat inválida.')
                    continue
                
                sender = message.get('sender', 'unknown')
                display_name = content.get('display_name', 'unknown')
                text = content.get('text', '')
                scope = content.get('scope', 'public')
                
                if sender.casefold() == BOT_NAME.casefold():
                    label = 'Inteligência Artificial'
                else:
                    label = 'Privado' if scope == 'private' else 'Público'
                
                print(f'\n[{label}] {display_name} (@{sender}): {text}')
                
            elif message_type == 'users':
                if not isinstance(content, list):
                    raise ValueError('Lista de usuários inválida.')
                        
                print('\nUsuários online: ')
                        
                for user in content:
                    if not isinstance(user, dict):
                        raise ValueError('Dados do usuário inválido.')
                            
                    display_name = user.get('display_name')
                    user_name = user.get('username')
                            
                    if not isinstance(display_name, str) or not isinstance(user_name, str):
                        raise ValueError('Informações do usuário inválidas.')
                                
                    print(f' - {display_name} (@{user_name})')
            
            elif message_type == 'response':
                print(f'\nResposta: {content}')
                
            elif message_type == 'error':
                print(f'\nErro no servidor: {content}')
                    
            else:
                print(f'Tipo de mensagem não suportada: {message_type}')
    
    except(OSError, ValueError, UnicodeError) as error:
        if not stop_event.is_set():
            print(f'Erro no recebimento: {error}')
            
    finally:
        stop_event.set()


def send_message(connection, username, stop_event):
    print(
    'Comandos:\n'
    '/users - Listar os usuários\n'
    '/exit - Sair do chat\n'
    '@username mensagem - Enviar mensagem privada\n'
    '@bot pergunta - Consultar a inteligência artificial'
)
    
    while not stop_event.is_set():
        try:
            content = input('Informe sua mensagem: ').strip()
        except EOFError:
            break
        
        if stop_event.is_set():
            break
        
        try:
            message = prepare_message(username, content)
        except ValueError as error:
            print(error)
            continue
        send_json(connection, message)
        if message['message_type'] == 'disconnection':
            break
        
    
def start_client():
    try:
        with connect_to_server() as client:
            if TLS_ENABLED:
                print(f'Conexão segura estabelecida: {client.version()}')
            else:
                print('Conectado sem TLS.')
            print(f'Conectado ao {HOST}:{PORT}')
            with client.makefile('r', encoding=ENCODING) as reader:
                username = identify_client(client, reader)
                client.settimeout(None)
                stop_event = threading.Event()
                receiver_thread = threading.Thread(
                    target=receive_messages, args=(reader, stop_event),
                    name='message_receiver', daemon=True
                )
                receiver_thread.start()
                try:
                    send_message(client, username, stop_event)
                finally:
                    stop_event.set()
                    try:
                        client.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    receiver_thread.join(timeout=2)

        print("Cliente parou")

    except ssl.SSLCertVerificationError as error:
        print(f'A validação do certificado TLS falhou: {error}')
    
    except (OSError, ValueError, KeyError, AttributeError) as error:
        print(f"Erro de comunicação: {error}")


if __name__ == '__main__':
    from client_gui import main
    main()
