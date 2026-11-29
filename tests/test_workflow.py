import json
from pathlib import Path
import sys
import types
import pytest

from tunelock.core import VARIANTS, SearchConfig, cases, catalog, search, evaluate, case_fingerprint
from tunelock.scanner import scan
from tunelock import store, workflow

@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store,"DB_PATH",tmp_path/"data.sqlite3")

def test_catalog_queries_have_known_answers():
    assert len(catalog())>=400
    assert len(cases())>=500
    assert case_fingerprint()
    for c in cases()[:30]:
        assert evaluate(c["query"],c["expected"],VARIANTS["baseline"])["hit"]

def test_variant_validation_rejects_untrusted_code_and_bad_threshold():
    with pytest.raises(ValueError):SearchConfig.parse({"key":"x","algorithm":"__import__","candidate_limit":1})
    with pytest.raises(ValueError):SearchConfig.parse({"key":"x","algorithm":"indexed","candidate_limit":0})
    with pytest.raises(ValueError):SearchConfig.parse({"key":"x","algorithm":"indexed","candidate_limit":12,"threshold":3})
    assert SearchConfig.parse(json.dumps(VARIANTS["evolve_12"].value())) == VARIANTS["evolve_12"]

def test_scanner_is_readonly(tmp_path):
    path=tmp_path/"constants.py"
    path.write_text("CACHE_TTL=24\nRETRY_TIMEOUT = 5\nUNRELATED=1\n")
    original=path.read_bytes()
    result=scan(path)
    assert {x["name"] for x in result["candidates"]}=={"CACHE_TTL","RETRY_TIMEOUT"}
    assert path.read_bytes()==original

def test_local_rehearsal_is_paired_and_not_flagsmith():
    result=workflow.benchmark(mode="local",n=36,seed=42)
    assert result["queries"]==36
    assert result["executions"]==108
    assert "not Flagsmith" in result["source"]
    assert {x["variant"] for x in result["results"]}==set(VARIANTS)
    assert store.get_run(result["run_id"])["case_set_sha"]==case_fingerprint()

def test_human_approval_and_no_remote_mutation(monkeypatch):
    result=workflow.benchmark(mode="local",n=75,seed=42)
    proposal=workflow.propose(result["run_id"])
    assert proposal["status"]=="pending"
    assert len(proposal["gates"])==3
    with pytest.raises(ValueError,match="Type exactly"):
        workflow.approve(proposal["id"],"yes")
    assert store.get_proposal(proposal["id"])["status"]=="pending"
    approved=workflow.approve(proposal["id"],f"APPROVE {proposal['id']}")
    assert approved["status"]=="approved"
    preview=workflow.promote(proposal["id"],phrase="",apply=False)
    assert preview["dry_run"] is True
    assert preview["command"][:4]==["flagsmith","flag","update","tunelock_search_policy"]
    with pytest.raises(ValueError):workflow.promote(proposal["id"],phrase="no",apply=True)
    monkeypatch.delenv("TUNELOCK_ALLOW_REMOTE_WRITES",raising=False)
    with pytest.raises(RuntimeError,match="opt in"):
        workflow.promote(proposal["id"],phrase=f"APPLY {proposal['id']}",apply=True)
    assert store.get_proposal(proposal["id"])["status"]=="approved"

def test_safe_gate_blocks_bad_candidate():
    rows=[
     {"variant":"baseline","n":100,"hits":100,"hit_rate":1,"p95_ms":8,"configuration":VARIANTS["baseline"].value()},
     {"variant":"evolve_12","n":100,"hits":82,"hit_rate":.82,"p95_ms":1,"configuration":VARIANTS["evolve_12"].value()},
     {"variant":"evolve_48","n":100,"hits":99,"hit_rate":.99,"p95_ms":2,"configuration":VARIANTS["evolve_48"].value()},
    ]
    data={"run_id":"gate-test-1","mode":"local","results":rows}
    store.save_run(data)
    p=workflow.propose("gate-test-1")
    assert p["selected"]=="evolve_48"
    gates={x["variant"]:x for x in p["gates"]}
    assert gates["evolve_12"]["passed"] is False
    assert gates["evolve_48"]["passed"] is True

def test_live_requires_key(monkeypatch, tmp_path):
    # The live SDK can read a previously saved key from .tunelock/, so
    # clearing only the environment variable does not simulate no credentials.
    # Isolate the saved key as well, without touching the user's connection.
    from tunelock import connection
    monkeypatch.delenv("FLAGSMITH_ENVIRONMENT_KEY", raising=False)
    monkeypatch.setattr(connection, "CONNECTION_FILE", tmp_path / "missing-connection.json")
    assert connection.settings()["FLAGSMITH_ENVIRONMENT_KEY"] == ""
    with pytest.raises(RuntimeError, match="required"):
        workflow.benchmark("flagsmith", 30)

def test_fake_flagsmith_sdk_boundary(monkeypatch):
    """Contract test only; *not* a real Flagsmith server integration test."""
    fmod=types.ModuleType('flagsmith')
    amod=types.ModuleType('flagsmith.analytics')
    class EventProcessorConfig:
        def __init__(self,max_buffer_items=20,flush_interval_seconds=10.0,events_url=None):
            self.max_buffer_items=max_buffer_items;self.flush_interval_seconds=flush_interval_seconds;self.events_url=events_url
    class Flag:
        enabled=True
        value=json.dumps(VARIANTS['evolve_48'].value())
        experiment={'in_experiment':True}
    class Flagsmith:
        def __init__(self,**kwargs):self.kwargs=kwargs;self.recorded=[]
        def get_experiment_flag(self,name,identifier):
            assert name=='tunelock_search_policy'
            return Flag()
        def track_event(self,name,identifier,value=None):self.recorded.append((name,identifier,value))
        def flush_events(self):self.recorded.append(('flushed',))
        def close(self,timeout_seconds=5):self.recorded.append(('closed',timeout_seconds))
    fmod.Flagsmith=Flagsmith
    amod.EventProcessorConfig=EventProcessorConfig
    monkeypatch.setitem(sys.modules,'flagsmith',fmod)
    monkeypatch.setitem(sys.modules,'flagsmith.analytics',amod)
    monkeypatch.setenv('FLAGSMITH_ENVIRONMENT_KEY','test-key')
    monkeypatch.setenv('FLAGSMITH_EVENTS_URL','http://127.0.0.1:8000/api/')
    from tunelock.flagsmith_bridge import LiveFlags
    cli=LiveFlags()
    config,enrolled=cli.resolve('person-1')
    assert enrolled and config.key=='evolve_48'
    assert cli.client.kwargs['event_processor_config'].events_url.endswith('/api/')
    cli.event('tunelock_search_hit','person-1',1)
    assert cli.client.recorded==[('tunelock_search_hit','person-1',1)]
    assert cli.client.kwargs['event_processor_config'].max_buffer_items >= 1000
    cli.flush()
    cli.close()
    assert cli.client.recorded[-2:] == [('flushed',), ('closed',30.0)]

def test_connect_requires_key_and_does_not_write_management_token(monkeypatch,tmp_path):
    from tunelock import connection
    monkeypatch.setattr(connection, 'CONNECTION_FILE', tmp_path/'safe'/'flagsmith-connection.json')
    assert connection.settings()['FLAGSMITH_ENVIRONMENT_KEY'] == ''
    connection.save_connection('sdk-secret')
    loaded = connection.settings()
    assert loaded['FLAGSMITH_ENVIRONMENT_KEY'] == 'sdk-secret'
    assert loaded['FLAGSMITH_EVENTS_URL'] == ''
    raw = connection.CONNECTION_FILE.read_text()
    assert 'sdk-secret' in raw and 'MANAGEMENT' not in raw
    assert '.tunelock' in (Path('.gitignore').read_text())


def test_connect_requires_both_selfhost_urls(monkeypatch,tmp_path):
    from tunelock import connection
    monkeypatch.setattr(connection, 'CONNECTION_FILE', tmp_path/'connection.json')
    with pytest.raises(ValueError,match='both SDK API and events'):
        connection.save_connection('sdk-key',api_url='http://local/api/v1/')
    assert not connection.CONNECTION_FILE.exists()


def test_sdk_is_closed_after_live_benchmark(monkeypatch):
    from tunelock import workflow
    from tunelock.core import VARIANTS
    calls=[]
    class Stub:
        def __init__(self):calls.append('init')
        def resolve(self, identity):return VARIANTS['baseline'],True
        def event(self, name, identity, value=None):calls.append(name)
        def flush(self):calls.append('flushed')
        def close(self):calls.append('closed')
    monkeypatch.setattr(workflow,'LiveFlags',Stub)
    out=workflow.benchmark('flagsmith',n=3,seed=42)
    assert out['executions']==3
    assert calls[-1]=='closed'

def test_live_benchmark_flushes_after_fifty_queries(monkeypatch):
    from tunelock import workflow
    seen=[]
    class Stub:
        def resolve(self, identity):return VARIANTS['baseline'], True
        def event(self, name, identity, value=None):seen.append(('event',name))
        def flush(self):seen.append(('flush',))
        def close(self):seen.append(('close',))
    monkeypatch.setattr(workflow,'LiveFlags',Stub)
    result=workflow.benchmark('flagsmith',n=60,seed=73)
    assert result['executions']==60
    assert len([x for x in seen if x[0]=='flush'])==1
    assert seen[-1]==('close',)

def test_connect_warm_event_and_local_key_saved_without_printing(monkeypatch,tmp_path,capsys):
    from tunelock import connection
    from tunelock import flagsmith_bridge
    monkeypatch.setattr(connection,'CONNECTION_FILE',tmp_path/'connection.json')
    monkeypatch.delenv('FLAGSMITH_ENVIRONMENT_KEY',raising=False)
    inputs=iter([''])
    monkeypatch.setattr('builtins.input',lambda _: next(inputs))
    monkeypatch.setattr(connection,'getpass',lambda _: 'private-example-test-sdk-key')
    seen=[]
    class Dummy:
        def __init__(self):
            self.client=self
        def get_environment_flags(self):seen.append('read')
        def event(self,*args):seen.append(('event',)+args)
        def close(self):seen.append('closed')
    monkeypatch.setattr(flagsmith_bridge,'LiveFlags',lambda **kwargs: Dummy())
    output=connection.connect_interactive()
    assert output['ok'] and output['event']=='tunelock_warehouse_smoke'
    assert seen[0]=='read' and seen[-1]=='closed'
    assert connection.settings()['FLAGSMITH_ENVIRONMENT_KEY']=='private-example-test-sdk-key'
    assert 'private-example-test-sdk-key' not in capsys.readouterr().out


def test_agent_demo_is_tool_bounded_and_counts_full_provider_usage(monkeypatch, tmp_path):
    from tunelock import skill_agent
    monkeypatch.setattr(skill_agent, "ROOT", tmp_path)
    fake_tools = []
    monkeypatch.setattr(skill_agent, "_run_tool", lambda name, context: fake_tools.append(name) or {"ok": True})
    responses = [
        {"usage": {"prompt_tokens": 200, "completion_tokens": 42, "total_tokens": 242}, "choices": [{"message": {"tool_calls": [
            {"id": "call-good", "type": "function", "function": {"name": "read_flagsmith_flag", "arguments": "{}"}},
            {"id": "call-unsafe", "type": "function", "function": {"name": "delete_everything", "arguments": "{}"}},
        ]}}]},
        {"usage": {"prompt_tokens": 280, "completion_tokens": 65, "total_tokens": 345}, "choices": [{"message": {"content": "The tool result needs human review."}}]},
    ]
    def provider(messages, model, key, base):
        return responses.pop(0)
    out = skill_agent.demo(model="example-model", max_steps=4, call_provider=provider)
    assert out["usage"] == {"prompt_tokens": 480, "completion_tokens": 107, "total_tokens": 587}
    assert out["model"] == "example-model"
    assert fake_tools == ["read_flagsmith_flag"]
    assert any(t["tool"] == "delete_everything" and not t["ok"] for t in out["tools"])
    assert (tmp_path / out["evidence_file"]).exists()
    saved = (tmp_path / out["evidence_file"]).read_text()
    assert "secret" not in saved


def test_agent_demo_refuses_non_https_external_provider(monkeypatch):
    from tunelock import skill_agent
    monkeypatch.setenv("OPENAI_BASE_URL", "http://not-local.example/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    with pytest.raises(RuntimeError, match="HTTPS"):
        skill_agent.demo(call_provider=lambda *_: None)


def test_agent_cli_missing_is_safe(monkeypatch):
    from tunelock import skill_agent
    monkeypatch.setattr(skill_agent.shutil, "which", lambda name: None)
    out = skill_agent._compact_flag_cli()
    assert out["ok"] is False
    assert "not installed" in out["reason"]


def test_selfhost_probe_explicit_key_without_cloud_mutation(monkeypatch, tmp_path):
    from tunelock import selfhost, connection
    saved = tmp_path / 'cloud-connection.json'
    saved.write_text('{"FLAGSMITH_ENVIRONMENT_KEY":"CLOUD-SECRET"}')
    monkeypatch.setattr(connection, 'CONNECTION_FILE', saved)
    monkeypatch.setattr(selfhost, 'ROOT', tmp_path)
    seen = []
    class Stub:
        def __init__(self, environment_key, api_url, events_url):
            seen.append((environment_key, api_url, events_url))
        def resolve(self, identity):
            seen.append(('resolve', identity))
            return VARIANTS['baseline'], False
        def event(self, *args): seen.append(('event',) + args)
        def flush(self): seen.append(('flush',))
        def close(self): seen.append(('close',))
    monkeypatch.setattr(selfhost, 'LiveFlags', Stub)
    result = selfhost.check(key='LOCAL-KEY')
    assert result['ok'] and result['resolved_variant'] == 'baseline'
    assert result['experiment_enrolled'] is False
    assert seen[0] == ('LOCAL-KEY', 'http://localhost:8000/api/v1/', 'http://localhost:8000/api/')
    assert ('flush',) in seen and seen[-1] == ('close',)
    assert 'LOCAL-KEY' not in (tmp_path / result['evidence_file']).read_text()
    assert saved.read_text() == '{"FLAGSMITH_ENVIRONMENT_KEY":"CLOUD-SECRET"}'


def test_selfhost_probe_rejects_unsafe_urls():
    from tunelock.selfhost import _validate_urls
    import pytest
    with pytest.raises(ValueError, match='Plain HTTP'):
        _validate_urls('http://example.com/api/v1/', 'http://example.com/api/')
    with pytest.raises(ValueError, match='same self-hosted origin'):
        _validate_urls('http://localhost:8000/api/v1/', 'http://localhost:8001/api/')
    with pytest.raises(ValueError, match='must end'):
        _validate_urls('http://localhost:8000/', 'http://localhost:8000/api/')
