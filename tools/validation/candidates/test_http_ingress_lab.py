"""No robot services: loopback sockets and deliberately inert callbacks only."""
import http.client
import importlib.util
import json
from pathlib import Path
import socket
import threading
import time

import pytest

spec = importlib.util.spec_from_file_location('http_ingress_lab', Path(__file__).with_name('http_ingress_lab.py'))
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


@pytest.fixture
def fixture():
    calls = []
    server = lab.Experiment(lambda task: calls.append(('normal', task)) or True,
                            lambda task: calls.append(('cancel', task)) or True,
                            'test-token', capacity=2, deadline_s=.7)
    yield server, calls
    server.close()


def request(port, *, token='test-token', data=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
    try:
        conn.request('POST', '/cancel', json.dumps({'task_id': 'id-1'}) if data is None else data,
                     {'Authorization': 'Bearer ' + token})
        res = conn.getresponse()
        return res.status, json.loads(res.read())
    finally:
        conn.close()


def incomplete(port, payload):
    sock = socket.create_connection(('127.0.0.1', port), timeout=1)
    sock.settimeout(2)
    sock.sendall(payload)
    return sock


def wait_for_slots(lane, available):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if lane.slots._value == available:
            return
        time.sleep(.005)
    pytest.fail('lane did not reach requested slot count')


@pytest.mark.parametrize('payload', [
    b'POST /cancel HTTP/1.1\r\nHost: localhost\r\n',
    b'POST /cancel HTTP/1.1\r\nAuthorization: Bearer test-token\r\nContent-Length: 100\r\n\r\n{',
])
def test_normal_slow_read_does_not_consume_cancel_capacity(fixture, payload):
    server, calls = fixture
    clients = [incomplete(server.normal.port, payload) for _ in range(2)]
    try:
        wait_for_slots(server.normal, 0)
        before = time.monotonic()
        status, data = request(server.cancel.port)
        assert time.monotonic() - before < .6
        assert status == 200 and data == {'requested': True, 'stopped': False}
        assert calls == [('cancel', 'id-1')]
        # Total deadline releases the slots even with a continuously open socket.
        wait_for_slots(server.normal, 2)
    finally:
        for conn in clients:
            conn.close()


def test_slow_trickle_cannot_extend_total_read_deadline(fixture):
    server, _ = fixture
    sock = incomplete(server.normal.port, b'P')
    try:
        started = time.monotonic()
        while time.monotonic() - started < 1.1:
            try:
                sock.sendall(b'O')
            except OSError:
                break
            time.sleep(.1)
        wait_for_slots(server.normal, 2)
    finally:
        sock.close()


def test_cancel_lane_can_itself_be_saturated_by_unauthenticated_connections(fixture):
    server, calls = fixture
    clients = [incomplete(server.cancel.port, b'POST /cancel HTTP/1.1\r\n') for _ in range(2)]
    try:
        wait_for_slots(server.cancel, 0)
        with pytest.raises((OSError, http.client.HTTPException)):
            request(server.cancel.port)
        assert not calls
        wait_for_slots(server.cancel, 2)
        assert request(server.cancel.port)[0] == 200
    finally:
        for client in clients:
            client.close()


def test_excess_normal_connections_do_not_create_workers(fixture):
    server, _ = fixture
    clients = [incomplete(server.normal.port, b'POST /cancel HTTP/1.1\r\n') for _ in range(2)]
    try:
        wait_for_slots(server.normal, 0)
        extra = socket.create_connection(('127.0.0.1', server.normal.port), timeout=1)
        extra.settimeout(1)
        try:
            assert extra.recv(1) == b''
        finally:
            extra.close()
        with server.normal._guard:
            assert len(server.normal._threads) == 2
        assert request(server.cancel.port)[0] == 200
    finally:
        for client in clients:
            client.close()


def test_auth_and_body_bounds_prevent_fake_manager_calls(fixture):
    server, calls = fixture
    assert request(server.cancel.port, token='bad')[0] == 401
    with pytest.raises((OSError, http.client.HTTPException)):
        request(server.cancel.port, data='x' * (lab.MAX_BODY + 1))
    assert calls == []


def test_callback_that_blocks_exhausts_only_its_lane():
    entered, release = threading.Event(), threading.Event()
    def blocked(_):
        entered.set()
        release.wait(3)
        return True
    server = lab.Experiment(blocked, lambda _: True, 't', capacity=1, deadline_s=.5)
    thread = threading.Thread(target=lambda: request(server.normal.port, token='t'), daemon=True)
    try:
        thread.start()
        assert entered.wait(2)
        assert request(server.cancel.port, token='t') == (200, {'requested': True, 'stopped': False})
    finally:
        release.set()
        thread.join(timeout=2)
        server.close()
