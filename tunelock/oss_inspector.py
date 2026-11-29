"""A credential-safe, read-only preflight for self-hosted Flagsmith.

Reads the configured value of `tunelock_search_policy` from the *real* local
Flagsmith SDK, validates the contract, and benchmarks that exact configuration
against the included challengers using an identical, reproducible sample.

No event tracking, admin API, remote updates, or experiment creation occurs.
The output is an offline preflight, NOT Flagsmith Experimentation statistics.
"""
from __future__ import annotations

from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import hashlib
import json
import os
import random

from .connection import ROOT
from .core import SearchConfig, VARIANTS, cases, evaluate, case_fingerprint
from .flagsmith_bridge import FLAG_NAME
from .selfhost import _validate_urls
from .workflow import _summary
from .lab import recipe

AUDIT_PATH = ROOT / '.tunelock' / 'selfhost-audit.json'
DEFAULT_SDK_URL = 'http://localhost:8000/api/v1/'


def _secure_sdk_url(sdk_url: str) -> str:
    # This preflight intentionally supports *local self-hosting only*: no
    # arbitrary remote hosts from a web form, and no SSRF/network scans.
    events_url = sdk_url.rstrip('/').removesuffix('/api/v1') + '/api/'
    _validate_urls(sdk_url, events_url)
    from urllib.parse import urlsplit
    if urlsplit(sdk_url).hostname not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('The OSS inspector is localhost-only')
    return sdk_url


def audit(*, key: str | None = None, sdk_url: str = DEFAULT_SDK_URL,
          queries: int = 90, seed: int = 73, save: bool = True, client_factory=None):
    """Return sanitized evidence comparing live local config to challengers.

    `key` is never logged, persisted, returned, or included in evidence. The
    dashboard can pass it in-memory from a password field over loopback.
    """
    if not isinstance(queries, int) or isinstance(queries, bool) or not 30 <= queries <= 500:
        raise ValueError('queries must be between 30 and 500')
    sdk_url = _secure_sdk_url(sdk_url)
    sdk_key = key or os.getenv('FLAGSMITH_SELFHOST_SDK_KEY')
    if not sdk_key:
        sdk_key = getpass('Local Flagsmith SDK key (hidden): ').strip()
    if not sdk_key or any(ch in sdk_key for ch in ('\n', '\r')):
        raise ValueError('A local SDK key is required')

    if client_factory is None:
        try:
            from flagsmith import Flagsmith
        except ImportError as e:
            raise RuntimeError('Install the Flagsmith SDK: python3 -m pip install -r requirements-live.txt') from e
        client_factory = Flagsmith
    # `enable_events=False` is essential: this is a read-only inspection,
    # unlike the official live experiment benchmark which emits events.
    client = client_factory(environment_key=sdk_key, api_url=sdk_url, enable_events=False)
    try:
        flag = client.get_environment_flags().get_flag(FLAG_NAME)
        if not flag or not getattr(flag, 'enabled', False):
            raise RuntimeError(f'The enabled {FLAG_NAME} feature was not found in local Flagsmith')
        value = flag.get_value() if callable(getattr(flag, 'get_value', None)) else getattr(flag, 'value', None)
        remote = SearchConfig.parse(value)
    finally:
        close = getattr(client, 'close', None)
        if callable(close):
            close()

    # Same cases, same order, same workload for every candidate. A configuration
    # read from self-hosted Flagsmith becomes the *baseline for this rehearsal*.
    configs = [('selfhost_active', remote)]
    for name in ('evolve_12', 'evolve_48'):
        challenger = VARIANTS[name]
        if challenger.value() != remote.value():
            configs.append((name, challenger))
    selected = random.Random(seed).choices(cases(), k=queries)
    rows = []
    for case in selected:
        for label, cfg in configs:
            outcome = evaluate(case['query'], case['expected'], cfg)
            rows.append({
                'variant': label, 'hit': bool(outcome['hit']),
                'latency_ms': outcome['latency_ms'], 'config': cfg.value(),
                'query': case['query'], 'expected': case['expected'],
                'returned': [item['id'] for item in outcome['results']],
            })
    summary = _summary(rows)
    reference = next(row for row in summary if row['variant'] == 'selfhost_active')
    gates = []
    for stats in summary:
        accuracy_ok = stats['hit_rate'] >= reference['hit_rate'] - .01
        latency_ok = stats['p95_ms'] <= max(.01, reference['p95_ms'] * 1.25)
        gates.append({
            'variant': stats['variant'], 'accuracy_ok': accuracy_ok,
            'latency_ok': latency_ok, 'sample_ok': stats['n'] >= 30,
            'passes_local_guardrails': bool(accuracy_ok and latency_ok and stats['n'] >= 30),
        })

    expected_config = SearchConfig.parse(recipe()['default']).value()
    actual_config = remote.value()
    differences = [
        {'field': field, 'recipe': expected_config[field], 'active': actual_config[field]}
        for field in expected_config if expected_config[field] != actual_config[field]
    ]
    canonical = json.dumps(remote.value(), sort_keys=True, separators=(',', ':'))
    report = {
        'ok': True,
        'mode': 'self-hosted Flagsmith OSS preflight (read-only)',
        'flagsmith_source': sdk_url,
        'feature': FLAG_NAME,
        'flag_read_verified': True,
        'active_config': remote.value(),
        'recipe_consistency': {
            'matches_default': not differences,
            'differences': differences,
            'meaning': 'Difference from the checked-in recipe, not proof of failure; dynamic config changes may be intentional.',
        },
        'active_config_sha256': hashlib.sha256(canonical.encode('utf-8')).hexdigest(),
        'query_sample': queries,
        'seed': seed,
        'case_set_sha': case_fingerprint(),
        'measurements': summary,
        'guardrails': gates,
        'sdk_events_sent': 0,
        'remote_changes': 0,
        'cloud_connection_untouched': True,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'limitations': [
            'Only the effective environment default value is inspected; this does not enumerate all segment/identity overrides or multivariate weights.',
            'Challengers execute locally; they are not self-hosted experiment assignments.',
            'Search data is synthetic; benchmark timings depend on local hardware and load.',
            'A passing guardrail is not statistical significance or production safety.',
            'No warehouse event ingestion or experimentation results are claimed.',
        ],
    }
    if save:
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        AUDIT_PATH.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        report['evidence_file'] = str(AUDIT_PATH.relative_to(ROOT)) if AUDIT_PATH.is_relative_to(ROOT) else str(AUDIT_PATH)
    return report


def saved():
    """Load only our JSON evidence file. No access to saved SDK credentials."""
    if not AUDIT_PATH.is_file():
        return {'ok': False, 'message': 'No local audit yet. Enter your local SDK key and run OSS Inspector.'}
    data = json.loads(AUDIT_PATH.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('mode') != 'self-hosted Flagsmith OSS preflight (read-only)':
        raise ValueError('Stored OSS audit is not valid')
    return data
