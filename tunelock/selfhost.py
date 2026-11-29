"""One-shot, read-only verification of a self-hosted Flagsmith integration.

The only remote write is one benign SDK analytics/experiment event.  Neither
FlagSmith admin credentials nor cloud connection settings are persisted.
"""
from __future__ import annotations

from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import uuid

from .connection import ROOT
from .flagsmith_bridge import LiveFlags, FLAG_NAME


def _validate_urls(sdk_url: str, events_url: str) -> tuple[str, str]:
    """Require explicit matching SDK/events origins and documented paths."""
    urls = []
    for value, suffix in ((sdk_url, '/api/v1/'), (events_url, '/api/')):
        p = urlsplit(value)
        if p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ValueError('A valid HTTP(S) Flagsmith URL is required')
        if p.scheme != 'https' and p.hostname not in ('localhost', '127.0.0.1', '::1'):
            raise ValueError('Plain HTTP is allowed for localhost only')
        if p.path.rstrip('/') + '/' != suffix:
            raise ValueError(f'Flagsmith URL must end with {suffix}')
        urls.append(p)
    if (urls[0].scheme, urls[0].hostname, urls[0].port) != (urls[1].scheme, urls[1].hostname, urls[1].port):
        raise ValueError('SDK and events URLs must use the same self-hosted origin')
    return sdk_url, events_url


def check(*, sdk_url: str = 'http://localhost:8000/api/v1/',
          events_url: str = 'http://localhost:8000/api/',
          key: str | None = None, save: bool = True):
    """Verify the configured feature using the genuine SDK and send a smoke event.

    Never reads the Cloud SDK credential cached under .tunelock/. Callers must
    provide a dedicated self-hosted environment key or enter it privately.
    """
    _validate_urls(sdk_url, events_url)
    selected_key = key or os.getenv('FLAGSMITH_SELFHOST_SDK_KEY') or getpass('Local Flagsmith Development SDK key (hidden): ').strip()
    if not selected_key:
        raise ValueError('Local SDK environment key is required')
    flags = LiveFlags(environment_key=selected_key, api_url=sdk_url, events_url=events_url)
    smoke = 'tl-selfhost-' + uuid.uuid4().hex[:12]
    try:
        # Direct API-backed feature read through exactly the same adapter as Cloud.
        config, enrolled = flags.resolve(smoke)
        flags.event('tunelock_selfhost_smoke', smoke, 1)
        flags.flush()
    finally:
        flags.close()
    report = {
        'ok': True,
        'mode': 'self-hosted Flagsmith (SDK)',
        'api_url': sdk_url,
        'feature': FLAG_NAME,
        'resolved_variant': config.key,
        'experiment_enrolled': enrolled,
        'event': 'tunelock_selfhost_smoke',
        'event_delivery': 'SDK flush/close attempted; verify ingestion in Warehouse',
        'cloud_connection_untouched': True,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }
    if save:
        outfile = ROOT / '.tunelock' / 'selfhost-verification.json'
        outfile.parent.mkdir(parents=True, exist_ok=True)
        outfile.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        report['evidence_file'] = str(outfile.relative_to(ROOT))
    return report
