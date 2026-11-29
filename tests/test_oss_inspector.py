"""Tests for the independent, read-only Flagsmith OSS inspector."""
from pathlib import Path
import json
import pytest
from tunelock import oss_inspector
from tunelock.core import VARIANTS


class FakeClient:
    def __init__(self, *, environment_key, api_url, enable_events):
        assert environment_key == 'LOCAL-TEST-KEY'
        assert api_url == 'http://localhost:8000/api/v1/'
        assert enable_events is False, 'The OSS inspector must not emit experiment events'
        self.closed = False

    def get_environment_flags(self):
        class Flags:
            def get_flag(self, name):
                assert name == 'tunelock_search_policy'
                class Flag:
                    enabled = True
                    def get_value(self):
                        return json.dumps(VARIANTS['baseline'].value())
                return Flag()
        return Flags()

    def close(self):
        self.closed = True


def test_oss_audit_read_only_and_redacted(monkeypatch, tmp_path):
    monkeypatch.setattr(oss_inspector, 'AUDIT_PATH', tmp_path / 'audit.json')
    fake = []
    def factory(**kwargs):
        o = FakeClient(**kwargs)
        fake.append(o)
        return o
    report = oss_inspector.audit(key='LOCAL-TEST-KEY', queries=90, client_factory=factory)
    assert report['ok'] is True
    assert report['flag_read_verified'] is True
    assert report['sdk_events_sent'] == report['remote_changes'] == 0
    assert report['active_config']['algorithm'] == 'linear'
    assert len(report['measurements']) == 3
    assert all(r['n'] == 90 for r in report['measurements'])
    assert fake[0].closed
    evidence = (tmp_path / 'audit.json').read_text()
    assert 'LOCAL-TEST-KEY' not in evidence
    assert 'CLOUD-SECRET' not in evidence
    assert oss_inspector.saved()['ok'] is True


def test_oss_audit_rejects_unsafe_urls_and_missing_key(monkeypatch):
    monkeypatch.delenv('FLAGSMITH_SELFHOST_SDK_KEY', raising=False)
    with pytest.raises(ValueError, match='Plain HTTP'):
        oss_inspector.audit(key='LOCAL-TEST-KEY', sdk_url='http://external.example/api/v1/', client_factory=FakeClient)
    with pytest.raises(ValueError, match='localhost-only'):
        oss_inspector.audit(key='LOCAL-TEST-KEY', sdk_url='https://example.org/api/v1/', client_factory=FakeClient)
    with pytest.raises(ValueError, match='queries'):
        oss_inspector.audit(key='LOCAL-TEST-KEY', queries=5, client_factory=FakeClient)


def test_oss_audit_rejects_invalid_remote_config():
    class Bad(FakeClient):
        def get_environment_flags(self):
            class Flags:
                def get_flag(self, name):
                    class Flag:
                        enabled = True
                        def get_value(self):
                            return '{"algorithm":"surprise","candidate_limit":12}'
                    return Flag()
            return Flags()
    with pytest.raises(ValueError, match='Unknown algorithm'):
        oss_inspector.audit(key='LOCAL-TEST-KEY', queries=30, save=False, client_factory=Bad)


def test_oss_audit_does_not_read_saved_cloud_credentials(monkeypatch, tmp_path):
    monkeypatch.delenv('FLAGSMITH_SELFHOST_SDK_KEY', raising=False)
    from tunelock import connection
    saved_cloud = tmp_path / 'flagsmith-connection.json'
    saved_cloud.write_text('{"FLAGSMITH_ENVIRONMENT_KEY":"CLOUD-SECRET"}')
    monkeypatch.setattr(connection, 'CONNECTION_FILE', saved_cloud)
    monkeypatch.setattr(oss_inspector, 'getpass', lambda prompt: 'LOCAL-TEST-KEY')
    report = oss_inspector.audit(queries=30, save=False, client_factory=FakeClient)
    assert report['ok']
    assert 'CLOUD-SECRET' not in json.dumps(report)
    assert saved_cloud.read_text() == '{"FLAGSMITH_ENVIRONMENT_KEY":"CLOUD-SECRET"}'


def test_dashboard_has_secure_oss_controls():
    from tunelock import web
    html = web.INDEX.read_text(encoding='utf-8')
    assert 'type="password"' in html
    assert '/api/selfhost-audit' in html
    assert 'Self-hosted Flagsmith Inspector' in html
