"""FlagForge checks: reviewable plans, local-only CLI calls, no source rewriting."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tunelock import flagforge


FILE = 'examples/tuning_example.py'
NAMES = ['SEARCH_CANDIDATE_LIMIT', 'RETRY_TIMEOUT_MS']


def _fake_runner(existing=None, fail_on_create=None):
    calls = []
    current = list(existing or [])

    def run(args, *, timeout, env, cwd):
        assert args[:3] == ['flagsmith', '--api-url', 'http://localhost:8000']
        assert '--project' in args and '--no-input' in args
        assert env['FLAGSMITH_API_KEY'] == 'LOCAL-ONLY-TEST-KEY'
        assert 'FLAGSMITH_ENVIRONMENT_KEY' not in env
        assert 'FLAGSMITH_API_URL' not in env
        assert Path(cwd).is_dir()
        calls.append(args)
        if 'list' in args:
            return SimpleNamespace(returncode=0, stdout=json.dumps(current), stderr='')
        if 'create' in args:
            name = args[args.index('create') + 1]
            if fail_on_create == name:
                return SimpleNamespace(returncode=1, stdout='', stderr='test failure')
            current.append({'name': name, 'default_value': args[args.index('--value') + 1]})
            return SimpleNamespace(returncode=0, stdout='{}', stderr='')
        raise AssertionError('Unexpected CLI command: ' + str(args))

    return run, calls


def test_preview_is_read_only_and_includes_individual_defaults():
    path = flagforge._source(FILE)
    before = path.read_bytes()
    out = flagforge.preview(FILE, NAMES)
    assert out['remote_changes'] == 0 and out['source_modified'] is False
    assert out['flag_count'] == 2
    assert [f['flag'] for f in out['flags']] == ['zg_search_candidate_limit', 'zg_retry_timeout_ms']
    assert [f['default_value'] for f in out['flags']] == [12, 300]
    assert out['file'] == FILE and len(out['plan_id']) == 16
    assert path.read_bytes() == before


def test_no_implicit_mutation_even_if_credentials_supplied():
    runner, calls = _fake_runner()
    out = flagforge.create(FILE, NAMES, '', 'TUNELOCK-local',
                           master_key='LOCAL-ONLY-TEST-KEY', runner=runner,
                           healthy=lambda: True)
    assert out['remote_changes'] == 0
    assert not calls


def test_explicit_local_creation_has_exact_confirmation_and_flag_names(monkeypatch):
    runner, calls = _fake_runner()
    monkeypatch.setattr(flagforge.shutil, 'which', lambda cmd: '/usr/bin/flagsmith')
    monkeypatch.setenv('FLAGSMITH_ENVIRONMENT_KEY', 'CLOUD-SDK-DO-NOT-USE')
    monkeypatch.setenv('FLAGSMITH_API_URL', 'https://api.flagsmith.com')
    plan = flagforge.preview(FILE, NAMES)
    with pytest.raises(ValueError, match='confirmation phrase'):
        flagforge.create(FILE, NAMES, plan['plan_id'], 'TUNELOCK-local',
                         apply=True, phrase='NO', master_key='LOCAL-ONLY-TEST-KEY',
                         runner=runner, healthy=lambda: True)
    assert not calls
    out = flagforge.create(FILE, NAMES, plan['plan_id'], 'TUNELOCK-local',
                           apply=True, phrase=flagforge.APPROVAL, master_key='LOCAL-ONLY-TEST-KEY',
                           runner=runner, healthy=lambda: True)
    assert out['created'] == ['zg_search_candidate_limit', 'zg_retry_timeout_ms']
    assert out['cloud_connection_untouched'] is True
    assert len(calls) == 3  # list, create, create
    assert all('--api-url' in c and c[c.index('--api-url') + 1] == 'http://localhost:8000' for c in calls)


def test_collision_stops_all_writes(monkeypatch):
    monkeypatch.setattr(flagforge.shutil, 'which', lambda cmd: '/usr/bin/flagsmith')
    runner, calls = _fake_runner(existing=[{'name': 'zg_retry_timeout_ms', 'default_value': '999'}])
    plan = flagforge.preview(FILE, NAMES)
    with pytest.raises(ValueError, match='different default'):
        flagforge.create(FILE, NAMES, plan['plan_id'], 'TUNELOCK-local',
                         apply=True, phrase=flagforge.APPROVAL, master_key='LOCAL-ONLY-TEST-KEY',
                         runner=runner, healthy=lambda: True)
    assert len(calls) == 1  # list only; even unrelated new flags are left untouched


def test_existing_matching_values_are_idempotent(monkeypatch):
    monkeypatch.setattr(flagforge.shutil, 'which', lambda cmd: '/usr/bin/flagsmith')
    runner, calls = _fake_runner(existing=[{'name': 'zg_search_candidate_limit', 'default_value': '12'}])
    plan = flagforge.preview(FILE, NAMES)
    out = flagforge.create(FILE, NAMES, plan['plan_id'], 'TUNELOCK-local',
                           apply=True, phrase=flagforge.APPROVAL, master_key='LOCAL-ONLY-TEST-KEY',
                           runner=runner, healthy=lambda: True)
    assert out['already_present'] == ['zg_search_candidate_limit']
    assert out['created'] == ['zg_retry_timeout_ms']
    assert len(calls) == 2


def test_reject_source_changes_unknown_files_and_stale_plans(monkeypatch):
    with pytest.raises(ValueError, match='Variable not found'):
        flagforge.preview(FILE, ['NOT_A_FOUND_CONSTANT'])
    with pytest.raises(ValueError, match='in this project'):
        flagforge.preview('/etc/passwd', ['RETRY_TIMEOUT_MS'])
    plan = flagforge.preview(FILE, NAMES)
    with pytest.raises(ValueError, match='Scan changed'):
        flagforge.create(FILE, NAMES[:-1], plan['plan_id'], 'TUNELOCK-local',
                         apply=True, phrase=flagforge.APPROVAL, master_key='LOCAL-ONLY-TEST-KEY',
                         runner=lambda *a, **kw: (_ for _ in ()).throw(AssertionError('must not call')),
                         healthy=lambda: True)


def test_cannot_write_if_local_instance_is_down(monkeypatch):
    plan = flagforge.preview(FILE, NAMES)
    with pytest.raises(RuntimeError, match='not healthy'):
        flagforge.create(FILE, NAMES, plan['plan_id'], 'TUNELOCK-local',
                         apply=True, phrase=flagforge.APPROVAL, master_key='LOCAL-ONLY-TEST-KEY',
                         healthy=lambda: False)


def test_demo_html_includes_checkbox_and_bulk_approval():
    html = (flagforge.ROOT / 'tunelock/static/index.html').read_text()
    for marker in ('name="forge-item"', 'id="forge-preview"', 'id="forge-create"',
                   'id="forge-consent"', 'id="forge-key"', '/api/forge-preview', '/api/forge-create'):
        assert marker in html
