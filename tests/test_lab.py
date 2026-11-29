"""Lab Capsule tests: no Cloud writes, no unexpected mutation, reliable guidance."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tunelock import lab


def result(rc=0, stdout='[]', stderr=''):
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)


def test_recipe_is_versioned_and_configurations_are_valid():
    r = lab.recipe()
    assert r['schema_version'] == 1
    assert [x['key'] for x in r['variants']] == ['evolve_12', 'evolve_48']
    assert r['metric']['type'] == 'Occurrence'
    assert r['metric']['event'] != 'tunelock_warehouse_smoke'


def test_doctor_read_only_and_actionable(monkeypatch, tmp_path):
    monkeypatch.setattr(lab.shutil, 'which', lambda name: '/usr/bin/docker' if name == 'docker' else None)
    calls = []
    def runner(args, **kwargs):
        calls.append(args)
        return result()
    diag = lab.doctor(runner=runner, healthy=lambda: False, workspace=tmp_path)
    assert diag['checks']['docker_engine']
    assert diag['checks']['compose_v2']
    assert not diag['checks']['flagsmith_local_healthy']
    assert diag['writes'] == 0
    assert 'lab-up' in diag['next_step']
    assert all('up' not in call for call in calls)


def test_lab_up_preserves_already_running_server():
    res = lab.up(healthy=lambda: True, busy=lambda p: True,
                 runner=lambda *a, **kw: pytest.fail('Should never restart a healthy instance'))
    assert res['already_running']


def test_lab_up_refuses_ports_used_by_other_services(tmp_path):
    with pytest.raises(RuntimeError, match='port 8000 or 8001'):
        lab.up(workspace=tmp_path, healthy=lambda: False,
               busy=lambda p: p == 8001,
               runner=lambda *a, **kw: pytest.fail('Should not kill another service'))


def test_seed_is_preview_by_default_and_needs_exact_approval():
    r = lab.seed(project='MyLab', apply=False, runner=lambda *a, **kw: pytest.fail('Preview must not run CLI'))
    assert r['planned_steps'] == 3 and not r['applied']
    with pytest.raises(ValueError, match='SEED LOCAL LAB'):
        lab.seed(project='MyLab', apply=True,phrase='YES', master_key='local',healthy=lambda: True)


def test_seed_uses_only_local_host_and_local_key(monkeypatch):
    monkeypatch.setattr(lab.shutil, 'which', lambda name: '/usr/bin/flagsmith' if name == 'flagsmith' else None)
    monkeypatch.setenv('FLAGSMITH_API_KEY','CLOUD-SECRET')
    monkeypatch.setenv('FLAGSMITH_ENVIRONMENT_KEY','CLOUD-SDK')
    monkeypatch.setenv('FLAGSMITH_PROJECT','CLOUD-PROJECT')
    calls = []
    def runner(argv, *, timeout, env, cwd):
        calls.append((argv,env,cwd))
        assert env['FLAGSMITH_API_KEY'] == 'LOCAL-MASTER'
        assert 'FLAGSMITH_ENVIRONMENT_KEY' not in env
        assert 'FLAGSMITH_PROJECT' not in env
        assert 'http://localhost:8000' in argv
        assert not any('CLOUD-' in str(arg) for arg in argv)
        if 'list' in argv: return result(stdout='[]')
        return result(stdout='{}')
    report = lab.seed(project='TUNELOCK-local',organisation='LocalOrg',apply=True,
                      phrase='SEED LOCAL LAB',master_key='LOCAL-MASTER',
                      runner=runner,healthy=lambda: True)
    assert report['applied']
    assert len(calls) == 4
    assert not any('LOCAL-MASTER' in json.dumps(r) for r in [report])
    assert len({c[2] for c in calls}) == 1
    assert not Path(calls[0][2]).exists() # CLI works in an isolated temp dir


def test_seed_refuses_to_change_existing_flag(monkeypatch):
    monkeypatch.setattr(lab.shutil, 'which',lambda name: '/usr/bin/flagsmith')
    n = []
    def runner(argv,**kwargs):
        n.append(argv)
        return result(stdout='[{"name":"tunelock_search_policy"}]')
    r = lab.seed(project='test',apply=True,phrase='SEED LOCAL LAB',master_key='LOCAL',
                 runner=runner, healthy=lambda:True)
    assert not r['applied']
    assert r['existing_feature_untouched'] is True
    assert len(n) == 1


def test_dashboard_shows_lab_setup_without_mutation_api():
    from tunelock.web import INDEX
    html = INDEX.read_text()
    assert 'Get from zero to a reproducible experiment' in html
    assert '/api/lab-doctor' in html
    assert '/api/lab-up' not in html


def test_oss_inspector_explains_recipe_drift():
    from tunelock import oss_inspector
    class FakeClient:
        def __init__(self, **kwargs): pass
        def get_environment_flags(self):
            class Flags:
                def get_flag(self, name):
                    class Flag:
                        enabled=True
                        def get_value(self):
                            return '{"key":"baseline","algorithm":"linear","candidate_limit":500,"threshold":0.15}'
                    return Flag()
            return Flags()
        def close(self): pass
    r = oss_inspector.audit(key='TEST',queries=30,save=False,client_factory=FakeClient)
    assert not r['recipe_consistency']['matches_default']
    assert r['recipe_consistency']['differences'][0]['field']=='candidate_limit'
    assert r['remote_changes']==0
