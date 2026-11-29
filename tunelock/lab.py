"""Lab Capsule: safe local Flagsmith bring-up, diagnostics and recipe-as-code.

The Docker setup follows upstream Flagsmith's official Compose. Seeding uses
its official CLI v2, is local-only, opt-in and idempotent. No Cloud credentials
are read, written, forwarded or modified.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen
from urllib.error import URLError
from getpass import getpass
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time

from .connection import ROOT
from .core import SearchConfig

BASE_URL = 'http://localhost:8000'
HEALTH = BASE_URL + '/health/liveness/'
RECIPE = ROOT / 'recipes' / 'search-lab.json'
DEFAULT_WORKSPACE = Path.home() / 'flagsmith-local'


def recipe():
    """Validate the versioned public capsule before using it."""
    data = json.loads(RECIPE.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or data.get('feature') != 'tunelock_search_policy':
        raise ValueError('Unsupported or unexpected recipe')
    configurations = [data['default'], *data['variants']]
    parsed = [SearchConfig.parse(value) for value in configurations]
    if [p.key for p in parsed] != ['baseline', 'evolve_12', 'evolve_48']:
        raise ValueError('Recipe keys do not match the verified search variants')
    if data.get('metric', {}).get('event') != 'tunelock_search_hit':
        raise ValueError('Recipe metric is not a TUNELOCK conversion event')
    return data


def _exec(argv, *, timeout=12, env=None, cwd=None):
    return subprocess.run(argv, capture_output=True, text=True, check=False,
                          timeout=timeout, env=env, cwd=cwd)


def _http_healthy(url=HEALTH, *, timeout=2, opener=urlopen):
    try:
        with opener(url, timeout=timeout) as response:
            return response.status == 200
    except (OSError, URLError, TimeoutError, ValueError):
        return False


def _port_busy(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def doctor(*, runner=_exec, healthy=_http_healthy, workspace=None):
    """Read-only diagnostics consumed by both the CLI and the GUI.

    No network is contacted except localhost and Docker itself.
    """
    workspace = Path(workspace or DEFAULT_WORKSPACE)
    docker = shutil.which('docker') is not None
    daemon = False
    compose = False
    if docker:
        try:
            daemon = runner(['docker', 'info', '--format', '{{.ServerVersion}}'], timeout=6).returncode == 0
            compose = runner(['docker', 'compose', 'version'], timeout=6).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        live = bool(healthy())
    except (OSError, ValueError):
        live = False
    local_compose = (workspace / 'compose.yaml').is_file()
    if live:
        next_step = 'Open http://localhost:8000 and check your local project, then run the Inspector.'
    elif not docker:
        next_step = 'Install/start Docker Desktop with WSL integration, then run python3 run.py lab-up.'
    elif not daemon:
        next_step = 'Start the Docker engine, then run python3 run.py lab-up.'
    elif not compose:
        next_step = 'Install Docker Compose v2, then run python3 run.py lab-up.'
    else:
        next_step = 'Run python3 run.py lab-up to launch upstream Flagsmith locally.'
    return {
        'ok': True, 'mode': 'TUNELOCK Lab Capsule (read-only diagnostics)',
        'checks': {'docker_cli': docker, 'docker_engine': daemon,
                   'compose_v2': compose, 'upstream_compose_present': local_compose,
                   'flagsmith_local_healthy': live},
        'local_url': BASE_URL, 'recipe': 'recipes/search-lab.json',
        'next_step': next_step, 'cloud_connection_untouched': True,
        'writes': 0,
    }


def up(*, workspace=None, timeout=150, runner=_exec, healthy=_http_healthy,
       busy=_port_busy, script=None, sleep=time.sleep):
    """Start official upstream compose via the checked helper; never kill ports/data."""
    workspace = Path(workspace or DEFAULT_WORKSPACE).expanduser()
    if workspace.resolve() == ROOT.resolve() or workspace.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('Lab workspace must be outside the TUNELOCK repository')
    if healthy():
        return {'ok': True, 'already_running': True, 'url': BASE_URL,
                'message': 'Local Flagsmith is already healthy; no containers changed.'}
    if busy(8000) or busy(8001):
        raise RuntimeError('Local port 8000 or 8001 is occupied. Refusing to stop an unrelated service.')
    # Executing this shipped, reviewed script is intentional. It only touches
    # the independent workspace and never changes Cloud configurations.
    script = Path(script or ROOT / 'scripts' / 'selfhost-up.sh')
    if not script.is_file():
        raise RuntimeError('Missing scripts/selfhost-up.sh')
    process = runner(['bash', str(script), str(workspace)], timeout=max(60, timeout))
    if process.returncode:
        raise RuntimeError('Flagsmith startup failed; run docker compose ps/logs in ~/flagsmith-local. ' +
                           (process.stderr or '')[-400:])
    deadline = time.monotonic() + max(0, timeout)
    while time.monotonic() < deadline:
        if healthy():
            compose_file = workspace / 'compose.yaml'
            digest = hashlib.sha256(compose_file.read_bytes()).hexdigest() if compose_file.is_file() else None
            return {'ok': True, 'already_running': False, 'url': BASE_URL,
                    'compose_sha256': digest,
                    'message': 'Local instance healthy. Create a local account/project in the browser, then use lab-seed.'}
        sleep(2)
    raise RuntimeError('Compose started but Flagsmith health endpoint is not ready. Inspect docker compose logs; no data was removed.')


def _local_cli_environment(master_key):
    # Ignore any inherited Cloud Flagsmith credentials and project context.
    env = {k: v for k, v in os.environ.items() if not k.startswith('FLAGSMITH_')}
    env.update({'FLAGSMITH_API_KEY': master_key, 'FLAGSMITH_NO_INPUT': '1'})
    return env


def seed(*, project: str, organisation: str | None = None,
         apply=False, phrase='', master_key=None, runner=_exec,
         healthy=_http_healthy):
    """Create TUNELOCK's experiment flag/variants in the *local* project only.

    Always preview unless --apply and exact phrase are passed; refuses to modify
    any existing feature. Metrics and experiments are deliberately UI-configured.
    """
    manifest = recipe()
    if not project or len(project) > 100 or any(c in project for c in '\r\n'):
        raise ValueError('Explicit --project name or ID required')
    if organisation is not None and (len(organisation) > 100 or any(c in organisation for c in '\r\n')):
        raise ValueError('Invalid organisation')
    flag = manifest['feature']
    baseline = json.dumps(manifest['default'], separators=(',', ':'))
    planned = [
        ['feature', 'create', flag, '--enabled', '--value', baseline,
         '--description', 'TUNELOCK portable search experiment recipe'],
    ]
    for item in manifest['variants']:
        planned.append(['feature', 'variant', 'add', flag, '--value',
                        json.dumps(item, separators=(',', ':')),
                        '--type', 'string', '--key', item['key'], '--weight', '0'])
    result = {
        'ok': True, 'mode': 'local-only Flagsmith experiment recipe',
        'project': project, 'organisation': organisation,
        'feature': flag, 'planned_steps': len(planned),
        'metrics': [manifest['metric'], manifest['guardrail']],
        'manual_next_step': 'Enable Flagsmith database warehouse, create metrics, and start the A/B/C experiment in local Flagsmith UI.',
        'remote_host': BASE_URL, 'cloud_connection_untouched': True,
        'applied': False,
    }
    if not apply:
        result['next_step'] = 'Preview only. Rerun with --apply --phrase "SEED LOCAL LAB" and a local organisation Master API key.'
        return result
    if phrase != 'SEED LOCAL LAB':
        raise ValueError('Exact phrase SEED LOCAL LAB required before any local write')
    if not healthy():
        raise RuntimeError('Local Flagsmith is not healthy; refusing to send writes')
    if shutil.which('flagsmith') is None:
        raise RuntimeError('Official Flagsmith CLI v2 is required for local feature provisioning')
    selected_key = master_key or os.getenv('FLAGSMITH_SELFHOST_API_KEY') or getpass('Local Flagsmith Organisation API key (hidden): ').strip()
    if not selected_key or '\n' in selected_key or '\r' in selected_key:
        raise ValueError('Local master API key required')
    env = _local_cli_environment(selected_key)
    # CLI context strictly tied to the local server. No flagsmith.json from
    # current/cloud repo, no accidental requests to api.flagsmith.com.
    cli = ['flagsmith', '--api-url', BASE_URL, '--project', project, '--no-input']
    if organisation:
        cli += ['--organisation', organisation]
    with tempfile.TemporaryDirectory(prefix='tunelock-local-cli-') as workdir:
        check = runner(cli + ['feature', 'list', '--json'], timeout=20, env=env, cwd=workdir)
        if check.returncode:
            raise RuntimeError('Could not list LOCAL project features. Check local organisation API key and project name. ' +
                               (check.stderr or '')[-350:])
        try:
            listing = json.loads(check.stdout)
        except json.JSONDecodeError as e:
            raise RuntimeError('Flagsmith CLI did not return a valid JSON feature list') from e
        if not isinstance(listing, list):
            raise RuntimeError('Unexpected Flagsmith feature listing: refusing to provision blindly')
        if any(isinstance(f, dict) and f.get('name') == flag for f in listing):
            result['existing_feature_untouched'] = True
            result['message'] = 'Feature already exists; no changes made. Use the OSS Inspector to validate it.'
            return result
        executed = []
        for step in planned:
            cmd = runner(cli + step + ['--json'], timeout=25, env=env, cwd=workdir)
            if cmd.returncode:
                raise RuntimeError(f'LOCAL provisioning partially completed ({len(executed)}/{len(planned)} steps). ' +
                                   'Inspect the local feature before retrying. ' + (cmd.stderr or '')[-320:])
            executed.append(' '.join(step[:3]))
    result.update({'applied': True, 'executed_steps': executed,
                   'message': 'Created LOCAL feature and two variants; no Cloud/experiment changes.'})
    return result
