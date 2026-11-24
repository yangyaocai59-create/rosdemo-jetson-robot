import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from runtime import task_client


def test_query_original_request_id_without_creating_new_task(tmp_path, monkeypatch, capsys):
    token_dir = tmp_path / 'rosdemo_tasks'
    token_dir.mkdir()
    (token_dir / 'access_token').write_text('test-token')
    monkeypatch.setattr(task_client.Path, 'home', lambda: tmp_path)
    captured = []
    class Response:
        def __enter__(self): return io.BytesIO(json.dumps({'accepted': True}).encode())
        def __exit__(self, *_): pass
    def open_request(request, timeout):
        captured.append((request.full_url, request.get_method(), request.data))
        return Response()
    monkeypatch.setattr(task_client.urllib.request, 'urlopen', open_request)
    monkeypatch.setattr(sys, 'argv', ['task', 'request-status', '--request-id', 'test-request-123'])
    assert task_client.main() == 0
    assert captured == [('http://127.0.0.1:8083/api/v1/requests/status?id=test-request-123', 'GET', None)]
    assert 'accepted' in capsys.readouterr().out


def test_motion_request_cannot_be_submitted_without_confirmation(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['task', 'find'])
    monkeypatch.setattr(task_client.urllib.request, 'urlopen', lambda *a, **k: (_ for _ in ()).throw(AssertionError('must not send')))
    try:
        task_client.main()
        assert False, 'confirmation should be mandatory'
    except SystemExit as exc:
        assert exc.code == 2
