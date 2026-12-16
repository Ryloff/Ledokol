"""Create private Compose settings without putting secrets in the image."""
import os
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[2]
p = root / '.env'
fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, 'w') as f:
    f.write(f'BI_ADMIN_PASSWORD={secrets.token_urlsafe(32)}\nBI_APP_PASSWORD={secrets.token_urlsafe(32)}\n')
    f.write('BI_BIND_HOST=127.0.0.1\nBI_HTTP_PORT=3000\nGIGACHAT_CREDENTIALS=\n')
print('Created .env. Keep it private. Add the optional GigaChat key there, then docker compose up --build -d.')
