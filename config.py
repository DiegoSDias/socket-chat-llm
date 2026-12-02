from pathlib import Path

HOST = '127.0.0.1'
PORT = 5000

ENCODING = 'utf-8'

NAME_BOT = 'bot'

BASE_DIR = Path(__file__).resolve().parent

TLS_ENABLED = True

TLS_CERT_FILE = BASE_DIR / 'certificates' / 'server.crt'
TLS_KEY_FILE = BASE_DIR / 'certificates' / 'server.key'