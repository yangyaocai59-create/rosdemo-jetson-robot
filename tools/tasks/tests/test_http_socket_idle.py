"""Loopback-only socket timeout checks; the fake manager cannot spawn a robot."""
import json
import os
from pathlib import Path
import runpy
import socket
import struct
import subprocess
import sys
import time
import urllib.request


def test_idle_socket_closes_but_slow_handler_can_finish(tmp_path):
    fixture = Path(__file__).with_name('test_http_slow_preparation.py')
    child_source = runpy.run_path(str(fixture))['CHILD'].replace(
        'server.main()',
        '''server.CLIENT_SOCKET_IDLE_TIMEOUT_S = .2
OriginalVoice = server.VoiceBridge
class SafeVoice(OriginalVoice):
 def listen(self):
  time.sleep(.6)
  return {'text':'fake', 'motion_submitted':False}
server.VoiceBridge = SafeVoice
server.main()''')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, TEST_TASK_DIR=str(fixture.parent.parent),
               TEST_ENTERED=str(tmp_path/'entered'), TEST_RELEASE=str(tmp_path/'release'),
               TEST_DENIED_SPAWN=str(tmp_path/'spawned'))
    child = subprocess.Popen(
        [sys.executable, '-c', child_source, '--host', '127.0.0.1', '--port', str(port),
         '--state-dir', str(tmp_path/'state')], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    sockets = []
    try:
        key = tmp_path/'state/access_token'
        deadline = time.monotonic() + 5
        token = ''
        while time.monotonic() < deadline:
            if key.exists():
                token = key.read_text().strip()
            if token:
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=.2):
                        break
                except OSError:
                    pass
            time.sleep(.02)
        assert token, 'fake server did not create an access token'
        incomplete_header = socket.create_connection(('127.0.0.1', port), timeout=2)
        sockets.append(incomplete_header)
        incomplete_header.sendall(b'GET /api/v1/status HTTP/1.1\r\nHost: localhost\r\n')
        incomplete_body = socket.create_connection(('127.0.0.1', port), timeout=2)
        sockets.append(incomplete_body)
        incomplete_body.sendall((f'POST /api/v1/tasks HTTP/1.1\r\nHost: localhost\r\n'
                                 f'Authorization: Bearer {token}\r\nContent-Length: 4096\r\n\r\n'+'{').encode())
        time.sleep(.7)
        # Both reads have been idle longer than the configured timeout.
        assert incomplete_header.recv(1) == b''
        assert incomplete_body.recv(1) == b''
        url = f'http://127.0.0.1:{port}'
        headers = {'Authorization':'Bearer '+token, 'Content-Type':'application/json'}
        request = urllib.request.Request(url+'/api/v1/voice/listen', headers=headers, data=b'{}')
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=3) as response:
            assert json.load(response)['text'] == 'fake'
        assert time.monotonic()-started >= .5  # execution itself exceeds the socket idle timeout
        assert not (tmp_path/'spawned').exists()

        # A reset during the delayed handler must not be recorded as a reply
        # that was successfully delivered. It says nothing about task outcome.
        dropped = socket.create_connection(('127.0.0.1', port), timeout=2)
        dropped.sendall((f'POST /api/v1/voice/listen HTTP/1.1\r\nHost: localhost\r\n'
                         f'Authorization: Bearer {token}\r\nContent-Length: 2\r\n\r\n{{}}').encode())
        time.sleep(.1)
        dropped.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        dropped.close()
        time.sleep(.8)
        request = urllib.request.Request(url+'/api/v1/service-diagnostics', headers=headers)
        with urllib.request.urlopen(request, timeout=3) as response:
            rows = json.load(response)['requests']
        assert any(row['method'] == 'POST' and row['route'] == '<other>' and row['status'] is None
                   for row in rows)
    finally:
        for sock in sockets:
            sock.close()
        (tmp_path/'release').touch()
        child.terminate()
        child.wait(timeout=8)
        errors = child.stderr.read().decode(errors='replace')
        child.stderr.close()
        assert 'Traceback' not in errors
