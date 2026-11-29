"""FlagForge direct Management API tests; no live network or credentials."""
import io
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest
from tunelock import flagforge

FILE = 'examples/tuning_example.py'
NAMES = ['SEARCH_CANDIDATE_LIMIT']
KEY = 'local.full-secret-for-tests'


class RecordingOpener:
    def __init__(self, *, denied=False, existing=None):
        self.calls = []
        self.denied = denied
        self.existing = existing or []

    def open(self, request, timeout):
        url = request.full_url
        assert url.startswith('http://localhost:8000/api/v1/')
        assert request.get_header('Authorization') == 'Api-Key ' + KEY
        assert timeout == 7
        method = request.get_method()
        self.calls.append((method, url, request.data))
        if self.denied:
            raise HTTPError(url, 403, 'Forbidden', None, None)
        path = urlsplit(url).path
        if path == '/api/v1/projects/':
            payload = {'results': [{'id': 7, 'name': 'TUNELOCK', 'organisation': 12}], 'next': None}
        elif path == '/api/v1/organisations/':
            payload = [{'id': 12, 'name': 'HAck'}]
        elif path == '/api/v1/projects/7/features/' and method == 'GET':
            payload = {'results': self.existing, 'next': None}
        elif path == '/api/v1/projects/7/features/' and method == 'POST':
            posted = json.loads(request.data)
            assert posted['initial_value'] == '12'
            assert posted['default_enabled'] is True
            assert posted['name'] == 'zg_search_candidate_limit'
            payload = {'id': 18, 'name': posted['name'], 'initial_value': posted['initial_value']}
        else:
            raise AssertionError('unexpected API route ' + method + ' ' + path)
        return io.BytesIO(json.dumps(payload).encode())


def _create(opener, *, key=KEY, plan_id=None):
    plan = flagforge.preview(FILE, NAMES)
    return flagforge.create_via_api(
        FILE, NAMES, plan_id or plan['plan_id'], 'TUNELOCK', 'HAck',
        phrase=flagforge.APPROVAL, master_key=key,
        healthy=lambda: True, opener=opener,
    )


def test_direct_local_api_creates_one_approved_flag():
    fake = RecordingOpener()
    out = _create(fake)
    assert out['created'] == ['zg_search_candidate_limit']
    assert out['cloud_connection_untouched'] and out['source_modified'] is False
    assert [m for m, _, _ in fake.calls] == ['GET', 'GET', 'GET', 'POST']


def test_repeated_flag_creation_is_safe_no_op():
    fake = RecordingOpener(existing=[{'name': 'zg_search_candidate_limit', 'initial_value': '12'}])
    out = _create(fake)
    assert out['created'] == [] and out['already_present'] == ['zg_search_candidate_limit']
    assert all(m != 'POST' for m, _, _ in fake.calls)


def test_conflicting_value_stops_before_any_write():
    fake = RecordingOpener(existing=[{'name': 'zg_search_candidate_limit', 'initial_value': '999'}])
    with pytest.raises(ValueError, match='different default'):
        _create(fake)
    assert all(m != 'POST' for m, _, _ in fake.calls)


def test_direct_api_reports_actual_403_without_secret():
    fake = RecordingOpener(denied=True)
    with pytest.raises(RuntimeError, match='HTTP 403') as err:
        _create(fake)
    assert KEY not in str(err.value)
    assert all(m != 'POST' for m, _, _ in fake.calls)


def test_masked_key_rejected_before_network():
    fake = RecordingOpener()
    with pytest.raises(ValueError, match='FULL local Organisation API key'):
        _create(fake, key='G3DMQHno****************')
    assert not fake.calls


def test_plan_mismatch_prevents_all_requests():
    fake = RecordingOpener()
    with pytest.raises(ValueError, match='Source changed'):
        _create(fake, plan_id='invalid')
    assert not fake.calls


def test_ui_uses_direct_local_api_creation():
    src = (flagforge.ROOT / 'tunelock/web.py').read_text()
    assert 'flagforge.create_via_api(' in src
