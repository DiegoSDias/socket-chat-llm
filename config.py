from pathlib import Path

HOST = '127.0.0.1'
PORT = 5000

ENCODING = 'utf-8'

BASE_DIR = Path(__file__).resolve().parent

TLS_ENABLED = True

TLS_CERT_FILE = BASE_DIR / 'certificates' / 'server.crt'
TLS_KEY_FILE = BASE_DIR / 'certificates' / 'server.key'

BOT_NAME = 'bot'
BOT_DISPLAY_NAME = 'AI Assistant'

BOT_TOKEN_FILE = BASE_DIR / 'certificates' / 'bot.token'

BOT_SHARED_TOKEN = (
    BOT_TOKEN_FILE.read_text(encoding='utf-8').strip()
    if BOT_TOKEN_FILE.exists()
    else ''
)

OLLAMA_API_URL = 'http://127.0.0.1:11434/api/chat'
OLLAMA_MODEL = 'qwen3:1.7b'
OLLAMA_TIMEOUT = 120

BOT_HISTORY_LIMIT = None