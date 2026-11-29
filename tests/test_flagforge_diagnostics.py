"""Safely explain local project/key errors without attempting Cloud writes."""
import json
from types import SimpleNamespace
import pytest
from tunelock import flagforge

FILE = 'examples/tuning_example.py'
NAMES = ['SEARCH_CANDIDATE_LIMIT']

def _result(rc=0, data=None):
    return SimpleNamespace(returncode=rc, stdout=json.dumps(data or []), stderr='private-credential-must-not-appear')

def _runner(projects, *, project_fails=True, denied=False):
    calls = []
    def runner(argv, *, timeout, env, cwd):
        assert argv[:3] == ['flagsmith', '--api-url', 'http://localhost:8000']
        assert env['FLAGSMITH_API_KEY'] == 'LOCAL-ONLY-TEST-KEY'
        assert 'FLAGSMITH_ENVIRONMENT_KEY' not in env
        calls.append(argv)
        if argv[-3:] == ['project', 'list', '--json']:
            return _result(1 if denied else 0, projects)
        if argv[-3:] == ['feature', 'list', '--json']:
            if '--project' in argv and argv[argv.index('--project')+1] == '7' and not denied:
                return _result(data=[])
            return _result(rc=1)
        if 'create' in argv:
            return _result(data={})
        raise AssertionError('Unexpected command')
    return runner, calls

def _create(monkeypatch, runner, project):
    monkeypatch.setattr(flagforge.shutil, 'which', lambda cmd: '/usr/bin/flagsmith')
    p = flagforge.preview(FILE, NAMES)
    return flagforge.create(FILE,NAMES,p['plan_id'],project,apply=True,
                            phrase=flagforge.APPROVAL,master_key='LOCAL-ONLY-TEST-KEY',
                            runner=runner,healthy=lambda:True)

def test_project_name_mismatch_shows_visible_local_projects(monkeypatch):
    run, calls = _runner([{'name':'TUNELOCK-local','id':7}])
    with pytest.raises(ValueError, match='Available local projects: TUNELOCK-local') as err:
        _create(monkeypatch,run,'TUNELOCK')
    assert 'private-credential' not in str(err.value)
    assert len(calls) == 2
    assert not any('create' in a for a in calls)

def test_invalid_local_management_key_returns_useful_safe_message(monkeypatch):
    run,calls = _runner([],denied=True)
    with pytest.raises(RuntimeError,match='Organisation API key created in http://localhost:8000') as err:
        _create(monkeypatch,run,'TUNELOCK')
    assert 'private-credential' not in str(err.value)
    assert not any('create' in a for a in calls)

def test_retry_exact_match_using_local_project_id(monkeypatch):
    run,calls = _runner([{'name':'TUNELOCK-local','id':7}])
    out = _create(monkeypatch,run,'TUNELOCK-local')
    assert out['created'] == ['zg_search_candidate_limit']
    assert out['cloud_connection_untouched']
    assert any('--project' in a and a[a.index('--project')+1]=='7' for a in calls)
    assert not any('https://' in ' '.join(a) for a in calls)
