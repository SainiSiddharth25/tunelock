"""Local-only Flagsmith connection settings and an SDK event smoke check.

No management API tokens are needed or stored. The SDK environment key is
stored outside source control in .tunelock/ when the user elects to connect.
"""
from __future__ import annotations

from getpass import getpass
from pathlib import Path
import json
import os
import uuid

ROOT = Path(__file__).resolve().parent.parent
CONNECTION_FILE = ROOT / '.tunelock' / 'flagsmith-connection.json'
SETTINGS = ('FLAGSMITH_ENVIRONMENT_KEY', 'FLAGSMITH_SDK_API_URL', 'FLAGSMITH_EVENTS_URL')


def settings():
    saved = {}
    if CONNECTION_FILE.is_file():
        try:
            raw = json.loads(CONNECTION_FILE.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                saved = {k:v for k,v in raw.items() if k in SETTINGS and isinstance(v,str)}
        except (OSError, ValueError):
            raise ValueError('Invalid local Flagsmith connection file; repair or remove it')
    return {name: os.environ.get(name) or saved.get(name) or '' for name in SETTINGS}


def save_connection(key, api_url='', events_url=''):
    if not key or '\n' in key or '\r' in key:
        raise ValueError('A non-empty SDK environment key is required')
    if bool(api_url) != bool(events_url):
        raise ValueError('Self-hosted Flagsmith requires both SDK API and events URLs')
    CONNECTION_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'FLAGSMITH_ENVIRONMENT_KEY': key,
        'FLAGSMITH_SDK_API_URL': api_url,
        'FLAGSMITH_EVENTS_URL': events_url,
    }
    # Write with restrictive POSIX permissions; Windows security relies on the
    # existing user profile permissions. Never commit .tunelock/.
    fd = os.open(CONNECTION_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(payload, f)
    try:
        os.chmod(CONNECTION_FILE, 0o600)
    except OSError:
        pass


def connect_interactive():
    from .flagsmith_bridge import LiveFlags
    current = settings()
    print('TUNELOCK -> Flagsmith SDK setup (read/evaluate + a harmless test event).')
    print('No experiment or feature flags are changed. No management token is required.')
    if current['FLAGSMITH_ENVIRONMENT_KEY']:
        reuse = input('Reuse existing local/environment SDK key? [Y/n] ').strip().lower()
        key = current['FLAGSMITH_ENVIRONMENT_KEY'] if reuse in ('', 'y', 'yes') else getpass('Paste SDK environment key (hidden): ').strip()
    else:
        key = getpass('Paste SDK environment key (hidden): ').strip()
    if not key:
        raise ValueError('Empty key; copy an SDK environment key from Flagsmith Environment Settings')
    local = input('Using self-hosted Flagsmith instead of Cloud? [y/N] ').strip().lower() in ('y', 'yes')
    api_url = current['FLAGSMITH_SDK_API_URL'] if local else ''
    events_url = current['FLAGSMITH_EVENTS_URL'] if local else ''
    if local:
        api_url = input(f'SDK API URL [{api_url or "http://localhost:8000/api/v1/"}]: ').strip() or api_url or 'http://localhost:8000/api/v1/'
        events_url = input(f'Events URL [{events_url or "http://localhost:8000/api/"}]: ').strip() or events_url or 'http://localhost:8000/api/'
    flags = LiveFlags(environment_key=key, api_url=api_url, events_url=events_url)
    try:
        # A real read validates SDK reachability before persisting credentials.
        flags.client.get_environment_flags()
        identity = 'tl-warehouse-' + uuid.uuid4().hex[:12]
        flags.event('tunelock_warehouse_smoke', identity, 1)
    finally:
        flags.close()
    save_connection(key, api_url, events_url)
    return {
        'ok': True,
        'mode': 'self-hosted' if local else 'Flagsmith Cloud',
        'event': 'tunelock_warehouse_smoke',
        'message': 'SDK read succeeded; test event submitted to SDK for delivery, not yet verified in warehouse',
        'next': 'Watch Environment Settings -> Warehouse. Create the experiment only after status Connected.',
        'credentials_saved_locally': '.tunelock/flagsmith-connection.json',
    }
