"""Local sockets and fake handlers only; no task or robot launch."""
import io
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from http_limits import HeaderDeadlineReader,BoundedHTTPServer


class Connection:
    def settimeout(self,value):self.timeout=value


def test_header_parser_preserves_body_overread():
    raw=b'POST / HTTP/1.0\r\nContent-Length: 2\r\n\r\n{}'
    reader=HeaderDeadlineReader(io.BytesIO(raw),Connection())
    assert reader.readline()==b'POST / HTTP/1.0\r\n'
    assert reader.readline()==b'Content-Length: 2\r\n'
    assert reader.readline()==b'\r\n'
    reader.finish_headers()
    assert reader.read1(2)==b'{}'
    assert reader.read1(2)==b''


def test_header_total_budget_applies_across_lines():
    reader=HeaderDeadlineReader(io.BytesIO(b'abc\ndef\n'),Connection(),max_header_bytes=6)
    assert reader.readline()==b'abc\n'
    with pytest.raises(ValueError):reader.readline()


def test_header_deadline_rejects_late_buffered_line():
    now=[0.]
    reader=HeaderDeadlineReader(io.BytesIO(b'first\nlast\n'),Connection(),clock=lambda:now[0])
    assert reader.readline()==b'first\n'
    now[0]=6.
    with pytest.raises(TimeoutError):reader.readline()


def test_header_slow_drip_hits_total_deadline():
    reader,writer=socket.socketpair();stop=threading.Event()
    def drip():
        while not stop.wait(.02):
            try:writer.sendall(b'x')
            except OSError:return
    worker=threading.Thread(target=drip);worker.start()
    try:
        with reader.makefile('rb') as stream:
            wrapped=HeaderDeadlineReader(stream,reader,timeout_s=.12)
            with pytest.raises(TimeoutError):wrapped.readline()
    finally:
        stop.set();reader.close();writer.close();worker.join(1)


def test_ordinary_saturation_preserves_control_budget():
    with BoundedHTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler,ordinary_handlers=1,control_handlers=1) as server:
        ordinary=server.handler_budget('POST','/api/v1/tasks')
        assert ordinary.acquire(False)
        try:
            assert not server.handler_budget('GET','/api/v1/diagnostic-report').acquire(False)
            for method,path in [('GET','/api/v1/status'),('POST','/api/v1/cancel'),
                                ('POST','/api/v1/requests/revoke')]:
                control=server.handler_budget(method,path)
                assert control.acquire(False);control.release()
        finally:ordinary.release()


def test_excess_connection_is_closed_without_a_new_thread():
    with BoundedHTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler,max_connections=1) as server:
        left,right=socket.socketpair()
        try:
            assert server.connections.acquire(False)
            server.process_request(left,('127.0.0.1',0))
            right.settimeout(.5)
            assert right.recv(1)==b''
            server.connections.release()
        finally:left.close();right.close()
