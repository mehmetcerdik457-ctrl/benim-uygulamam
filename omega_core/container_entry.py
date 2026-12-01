"""Container entry point: no default credentials, no external DB destination."""
import os
from pathlib import Path
from psycopg.conninfo import make_conninfo
from omega_core.main import create_app

def read_required(path):
    value = Path(path).read_text(encoding='utf-8').strip()
    if not value:
        raise ValueError('empty required configuration')
    return value

app = create_app(
    make_conninfo(host='db', port=5432, dbname='omega_local', user='omega_http',
                  password=read_required('/run/secrets/api_password')),
    os.environ['OMEGA_DEVICE_ID'],
    Path('/run/secrets/device_public').read_bytes(),
)
