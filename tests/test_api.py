from pathlib import Path

import pytest

from hexudon.app.api import APIError, Client, Settings


def client(tmp_path):
    token = tmp_path / 'token.txt'
    token.write_text('test-secret')
    return Client(Settings('https://example.test', 'game', token, tmp_path, 2, 1, 1, {}, min_request_interval=0))


class Response:
    def __init__(self, data, status=200):
        self.status_code, self.data = status, data
        self.text = str(data)

    def json(self):
        return self.data


def test_auth_and_exact_submission_endpoint(tmp_path, monkeypatch):
    c = client(tmp_path)
    seen = []
    def request(method, url, **kwargs):
        seen.append((method, url, kwargs))
        return Response({'ok': True})
    monkeypatch.setattr(c.session, 'request', request)
    c.submit(0, [[-2]], 'practice')
    method, url, kwargs = seen[0]
    assert method == 'POST' and url.endswith('/practice/actions')
    assert kwargs['json'] == {'game_id': 'game', 'day': 0, 'actions': [[-2]]}
    assert kwargs['headers']['Authorization'] == 'Bearer test-secret'
    assert kwargs['allow_redirects'] is False


def test_http_error_hides_token_and_does_not_retry(tmp_path, monkeypatch):
    c = client(tmp_path)
    calls = []
    def request(*args, **kwargs):
        calls.append(args)
        return Response('test-secret rejected', 401)
    monkeypatch.setattr(c.session, 'request', request)
    with pytest.raises(APIError) as error:
        c.get('config')
    assert error.value.status == 401 and 'test-secret' not in str(error.value)
    assert len(calls) == 1


def test_semantic_rejection_is_not_success(tmp_path, monkeypatch):
    c = client(tmp_path)
    monkeypatch.setattr(c.session, 'request', lambda *a, **k: Response({'valid': False}))
    with pytest.raises(APIError):
        c.submit(0, [[-2]], 'practice')


def test_token_is_reloaded_each_request(tmp_path, monkeypatch):
    c = client(tmp_path)
    seen = []
    def request(*args, **kwargs):
        seen.append(kwargs['headers']['Authorization'])
        return Response({})
    monkeypatch.setattr(c.session, 'request', request)
    c.get('config')
    c.settings.token_file.write_text('new-secret')
    c.get('day')
    assert seen == ['Bearer test-secret', 'Bearer new-secret']


def test_rate_limited_get_retries_but_post_does_not(tmp_path, monkeypatch):
    c = client(tmp_path)
    responses = iter([Response({}, 429), Response({'ok': True})])
    waits = []
    monkeypatch.setattr('hexudon.app.api.time.sleep', waits.append)
    monkeypatch.setattr(c.session, 'request', lambda *a, **k: next(responses))
    assert c.get('config') == {'ok': True}
    assert waits == [1]
    calls = []
    def reject(*a, **k):
        calls.append(1)
        return Response({}, 429)
    monkeypatch.setattr(c.session, 'request', reject)
    with pytest.raises(APIError) as error:
        c.submit(0, [[-2]], 'practice')
    assert error.value.status == 429 and len(calls) == 1


def test_two_clients_share_request_pacing(tmp_path, monkeypatch):
    c = client(tmp_path)
    c.settings.min_request_interval = .35
    second = Client(c.settings)
    clock = [100.0]
    waits = []
    monkeypatch.setattr('hexudon.app.api.time.monotonic', lambda: clock[0])
    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds
    monkeypatch.setattr('hexudon.app.api.time.sleep', sleep)
    c._wait_for_slot()
    second._wait_for_slot()
    assert waits == pytest.approx([.35])
