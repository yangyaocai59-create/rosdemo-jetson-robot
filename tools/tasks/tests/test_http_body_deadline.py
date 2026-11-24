"""Absolute request-body deadline using a local socketpair, no robot stack."""
import socket
import sys
import threading
import time
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import CLIENT_SOCKET_IDLE_TIMEOUT_S, read_request_body, request_content_length


def test_complete_body_is_read_and_idle_timeout_restored():
    reader, writer = socket.socketpair()
    try:
        writer.sendall(b'{"ok":true}')
        with reader.makefile('rb') as stream:
            assert read_request_body(stream, reader, 11, .5) == b'{"ok":true}'
        assert reader.gettimeout() == CLIENT_SOCKET_IDLE_TIMEOUT_S
    finally:
        reader.close();writer.close()


def test_slow_drip_cannot_extend_absolute_deadline():
    reader, writer = socket.socketpair()
    stopped = threading.Event()
    def drip():
        while not stopped.wait(.025):
            try:writer.sendall(b'x')
            except OSError:return
    thread = threading.Thread(target=drip);thread.start()
    try:
        started=time.monotonic()
        with reader.makefile('rb') as stream, pytest.raises(TimeoutError):
            read_request_body(stream,reader,100,.14)
        assert time.monotonic()-started < 1.0
        assert reader.gettimeout() == CLIENT_SOCKET_IDLE_TIMEOUT_S
    finally:
        stopped.set();reader.close();writer.close();thread.join(1)


def test_closed_partial_body_is_not_accepted():
    reader, writer = socket.socketpair()
    try:
        writer.sendall(b'{');writer.shutdown(socket.SHUT_WR)
        with reader.makefile('rb') as stream, pytest.raises(ValueError,match='不完整'):
            read_request_body(stream,reader,2,.5)
    finally:
        reader.close();writer.close()


@pytest.mark.parametrize('headers', [[], [('Content-Length','1'),('Content-Length','1')],
    [('Content-Length','2'),('Transfer-Encoding','chunked')], [('Content-Length','+1')],
    [('Content-Length','4097')], [('Content-Length','0')], [('Content-Length','１')]])
def test_ambiguous_or_invalid_framing_rejected(headers):
    message=Message()
    for key,value in headers:message[key]=value
    with pytest.raises(ValueError):request_content_length(message)


def test_normal_framing_accepted():
    message=Message();message['Content-Length']='4096'
    assert request_content_length(message)==4096


def test_final_chunk_arriving_after_deadline_is_rejected(monkeypatch):
    import server
    clock=iter([10.,10.,16.])
    monkeypatch.setattr(server.time,'monotonic',lambda:next(clock))
    class Stream:
        def read1(self,n):return b'{}'
    class Connection:
        timeout=None
        def settimeout(self,value):self.timeout=value
    connection=Connection()
    with pytest.raises(TimeoutError):
        read_request_body(Stream(),connection,2,5)
    assert connection.timeout==CLIENT_SOCKET_IDLE_TIMEOUT_S
