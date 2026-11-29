"""FlagForge: turn reviewed ZeroGuess constants into LOCAL Flagsmith features.

No source modifications, no Cloud access, and no implicit mutation. A real
feature is created only after a preview, source fingerprint check and explicit
local-only management approval. The generated SDK snippet is a suggestion,
not an applied patch.
"""
from __future__ import annotations

from getpass import getpass
from pathlib import Path
import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile

from .connection import ROOT
from . import lab, scanner

APPROVAL = 'CREATE LOCAL FLAGS'
MAX_FILE_BYTES = 256_000
MAX_SELECTED = 8


def _source(file: str):
    if not isinstance(file, str) or not file or len(file) > 500:
        raise ValueError('Choose a Python source file inside this TUNELOCK project')
    path = Path(file).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    if not path.is_relative_to(ROOT.resolve()) or path.suffix != '.py' or not path.is_file():
        raise ValueError('FlagForge only accepts Python source files in this project')
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError('Source file is too large for this small demo scanner')
    return path


def _flag_name(variable: str):
    # Simple/portable identifiers only. Do not allow path/option injection.
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', variable):
        raise ValueError('Only simple ASCII Python variable names are supported')
    name = 'zg_' + variable.lower()
    if len(name) > 100:
        raise ValueError('Flag name is too long')
    return name


def _snippet(variable: str, flag: str, value):
    converter = 'int' if type(value) is int else 'float'
    # Client initialization is application-specific; this is an integration
    # snippet, not an automatic code rewrite.
    return (f'flag = flagsmith_client.get_environment_flags().get_flag({flag!r})\n'
            f'{variable} = {converter}(flag.get_value()) if flag and flag.enabled else {value!r}')


def preview(file: str, names: list[str]):
    """Compute a reproducible reviewed plan from the CURRENT scanned source."""
    path = _source(file)
    if not isinstance(names, list) or not (1 <= len(names) <= MAX_SELECTED):
        raise ValueError('Select between 1 and 8 variables')
    if any(not isinstance(name, str) for name in names) or len(set(names)) != len(names):
        raise ValueError('Variable names must be unique strings')
    discoveries = scanner.scan(path)['candidates']
    candidates = {item['name']: item for item in discoveries}
    if len(candidates) != len(discoveries):
        raise ValueError('Ambiguous repeated variables in this file; use a simpler source')
    flags = []
    for name in names:
        if name not in candidates:
            raise ValueError('Variable not found in the current source scan: ' + name[:80])
        item = candidates[name]
        value = item['value']
        if (type(value) not in (int, float) or not math.isfinite(value)
                or abs(value) > 100_000_000):
            raise ValueError('Numeric value is outside the supported preview range')
        flag = _flag_name(name)
        flags.append({
            'variable': name, 'flag': flag, 'default_value': value,
            'value_type': 'integer' if type(value) is int else 'decimal-as-string',
            'source_line': item['line'],
            'sdk_snippet': _snippet(name, flag, value),
        })
    if len({f['flag'] for f in flags}) != len(flags):
        raise ValueError('Selected variables map to duplicate flag names')
    source_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    relative_file = path.relative_to(ROOT.resolve()).as_posix()
    canonical = json.dumps({'file': relative_file, 'sha': source_sha256,
                            'flags': flags}, sort_keys=True, separators=(',', ':'))
    return {
        'ok': True,
        'mode': 'FlagForge local-only preview (no writes)',
        'file': relative_file, 'source_sha256': source_sha256,
        'plan_id': hashlib.sha256(canonical.encode()).hexdigest()[:16],
        'flags': flags, 'flag_count': len(flags),
        'remote_host': lab.BASE_URL,
        'source_modified': False, 'remote_changes': 0,
        'next_step': 'Review defaults and names, then approve creation using a LOCAL Organisation API key. '
                     'Creating flags does NOT connect your application; review the SDK snippets separately.',
    }


def create(file: str, names: list[str], plan_id: str, project: str,
           organisation: str | None = None, *, apply=False, phrase='',
           master_key=None, runner=lab._exec, healthy=lab._http_healthy):
    """Provision selected constant-backed features in the local project.

    Exact source/selection plan must match preview. Existing features are never
    updated, deleted, or silently overwritten. No workspace secrets are stored.
    """
    plan = preview(file, names)
    if not apply:
        return plan
    if not isinstance(plan_id, str) or plan_id != plan['plan_id']:
        raise ValueError('Scan changed or preview is missing; preview again before creating')
    if phrase != APPROVAL:
        raise ValueError('Exact confirmation phrase CREATE LOCAL FLAGS required')
    if (not isinstance(project, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,99}', project)):
        raise ValueError('Provide the exact LOCAL Flagsmith project name or ID')
    if organisation is not None and organisation != '' and (
            not isinstance(organisation, str) or
            not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,99}', organisation)):
        raise ValueError('Invalid local organisation name')
    if not healthy():
        raise RuntimeError('Local Flagsmith is not healthy at http://localhost:8000')
    if shutil.which('flagsmith') is None:
        raise RuntimeError('Install the official Flagsmith CLI v2 first')
    key = master_key
    if key is None:
        key = getpass('Local Flagsmith Organisation API key (hidden): ').strip()
    if not isinstance(key, str) or not key or len(key) > 4096 or '\n' in key or '\r' in key:
        raise ValueError('A LOCAL organisation API key is required')
    env = lab._local_cli_environment(key)
    cli = ['flagsmith', '--api-url', lab.BASE_URL, '--project', project, '--no-input']
    if organisation:
        cli.extend(['--organisation', organisation])
    created = []
    already_present = []
    try:
        with tempfile.TemporaryDirectory(prefix='tunelock-flagforge-') as workdir:
            try:
                listed = runner(cli + ['feature', 'list', '--json'], timeout=25, env=env, cwd=workdir)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError('Local Flagsmith CLI was unavailable or timed out') from exc
            if listed.returncode:
                # WSL users often paste a *Cloud* master key or the local SDK
                # environment key, or enter the Cloud project's name instead
                # of their self-hosted project name. Diagnose locally, never
                # echo the credential or unfiltered CLI stderr to the browser.
                root_cli = ['flagsmith', '--api-url', lab.BASE_URL, '--no-input']
                if organisation:
                    root_cli.extend(['--organisation', organisation])
                try:
                    projects = runner(root_cli + ['project', 'list', '--json'],
                                      timeout=25, env=env, cwd=workdir)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError('Local Flagsmith CLI could not check project access; '
                                       'verify the CLI and local server') from exc
                if projects.returncode:
                    raise RuntimeError('Local project access denied. Use an Organisation API key '
                                       'created in http://localhost:8000 (not the Cloud, GitHub, '
                                       'or Development SDK key). Check organisation permissions.')
                try:
                    project_rows = json.loads(projects.stdout)
                except (ValueError, TypeError) as exc:
                    raise RuntimeError('Local project list was not valid JSON; no changes made') from exc
                if not isinstance(project_rows, list):
                    raise RuntimeError('Unexpected local project list; no changes made')
                visible = [row for row in project_rows if isinstance(row, dict)
                           and isinstance(row.get('name'), str)
                           and isinstance(row.get('id'), int)]
                matching = [row for row in visible
                            if row['name'] == project or str(row['id']) == project]
                if len(matching) != 1:
                    names = ', '.join(row['name'][:60] for row in visible[:8]) or '(none)'
                    raise ValueError(f'Local project {project!r} is not accessible with this key. '
                                     f'Available local projects: {names}. '
                                     'Use the exact local project name, not the Cloud project name.')
                # The name resolver may fail when multiple organisations use a
                # similar project name. Retry with the confirmed numeric ID.
                cli = ['flagsmith', '--api-url', lab.BASE_URL,
                       '--project', str(matching[0]['id']), '--no-input']
                if organisation:
                    cli.extend(['--organisation', organisation])
                try:
                    listed = runner(cli + ['feature', 'list', '--json'],
                                    timeout=25, env=env, cwd=workdir)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError('Local feature lookup by project ID failed; no changes made') from exc
                if listed.returncode:
                    raise RuntimeError('Local project was found, but this management key cannot '
                                       'list its features. Verify the key belongs to the same '
                                       'self-hosted organisation and has feature access.')
            try:
                rows = json.loads(listed.stdout)
            except (ValueError, TypeError) as exc:
                raise RuntimeError('Local Flagsmith CLI returned unexpected feature list JSON') from exc
            if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get('name'), str) for r in rows):
                raise RuntimeError('Invalid feature list; refusing to create flags blindly')
            existing = {row['name']: row for row in rows}
            # Validate ALL collisions before making ANY changes. Repeat calls
            # with identical defaults become safe no-op operations.
            for item in plan['flags']:
                current = existing.get(item['flag'])
                if current is None:
                    continue
                current_value = current.get('default_value')
                if isinstance(current_value, dict):
                    current_value = current_value.get('value')
                if str(current_value) != str(item['default_value']):
                    raise ValueError(f'{item["flag"]} already exists with a different default; no flags created')
                already_present.append(item['flag'])
            for item in plan['flags']:
                if item['flag'] in already_present:
                    continue
                cmd = cli + ['feature', 'create', item['flag'], '--enabled',
                             '--value', str(item['default_value']),
                             '--description', f'FlagForge: {item["variable"]} from {plan["file"]}', '--json']
                try:
                    result = runner(cmd, timeout=25, env=env, cwd=workdir)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError(f'Flag creation interrupted after {len(created)} changes; check local Flagsmith') from exc
                if result.returncode:
                    raise RuntimeError(f'Local flag creation stopped after {len(created)} changes. '
                                       'Inspect existing flags before retrying; no rollback performed.')
                created.append(item['flag'])
    finally:
        # env and key live only in memory for this request; never log them.
        key = None
        env = None
    return {
        'ok': True, 'mode': 'FlagForge: explicitly approved local feature creation',
        'project': project, 'remote_host': lab.BASE_URL, 'plan_id': plan['plan_id'],
        'created': created, 'already_present': already_present,
        'remote_changes': len(created), 'source_modified': False,
        'cloud_connection_untouched': True,
        'next_step': 'Open the LOCAL Flagsmith Features page and verify the new flags. '
                     'Use the previewed SDK snippets to connect them in code after review. '
                     'Set up variations and experiments separately.',
    }
