import json
import uuid

from config import ENCODING, MAX_FRAME_SIZE

def create_message(message_type, sender, recipient, content, request_id=None):
    return {
        'request_id': str(uuid.uuid4() if request_id is None else request_id),
        'message_type': message_type,
        'sender': sender,
        'recipient': recipient,
        'content': content
    }
    
def send_json(connection, data):
    message = json.dumps(data, ensure_ascii=False) + '\n'
    encoded = message.encode(ENCODING)
    if len(encoded) > MAX_FRAME_SIZE:
        raise ValueError('Mensagem excede o limite de 64 KiB do protocolo.')
    connection.sendall(encoded)

def receive_json(reader):
    line = reader.readline(MAX_FRAME_SIZE + 1)
    
    if not line:
        return None
    if len(line.encode(ENCODING)) > MAX_FRAME_SIZE:
        raise ValueError('Mensagem excede o limite de 64 KiB do protocolo.')
    
    if not line.endswith('\n'):
        raise ValueError('Mensagem Incompleta.')
    
    data = json.loads(line)
    
    return data
