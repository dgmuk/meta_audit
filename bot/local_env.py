"""Read local settings without echoing secrets. Only explicit local commands use this."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def load_local_env():
    path = ROOT / '.env'
    if not path.is_file():
        raise SystemExit('Файл .env не найден.')
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        os.environ[key.strip()] = value

