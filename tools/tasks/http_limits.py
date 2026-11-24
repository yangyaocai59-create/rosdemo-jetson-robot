"""Bounded LAN HTTP transport. Limits are not a real-time emergency stop."""
from http.server import ThreadingHTTPServer
import threading
import time


class HeaderDeadlineReader:
    """Preserve over-read body bytes while bounding the entire header phase."""
    def __init__(self, stream, connection, *, timeout_s=5., idle_timeout_s=5., max_header_bytes=32768,
                 clock=time.monotonic):
        self.stream, self.connection = stream, connection
        self.clock, self.deadline = clock, clock()+timeout_s
        self.idle_timeout_s=idle_timeout_s
        self.remaining = max_header_bytes
        self.buffer = bytearray()
        self.headers = True

    def finish_headers(self):
        self.headers = False

    def _read(self, size):
        if self.headers:
            remaining = self.deadline-self.clock()
            if remaining <= 0:raise TimeoutError('HTTP header deadline')
            self.connection.settimeout(min(remaining,self.idle_timeout_s))
        data = self.stream.read1(size)
        if self.headers and self.clock() >= self.deadline:raise TimeoutError('HTTP header deadline')
        return data

    def readline(self, size=-1):
        limit = self.remaining+1 if size < 0 else min(size,self.remaining+1)
        while True:
            newline = self.buffer.find(b'\n',0,limit)
            if newline >= 0 or len(self.buffer) >= limit:
                count = newline+1 if newline >= 0 else limit
                break
            data = self._read(min(4096,limit-len(self.buffer)))
            if not data:
                count = len(self.buffer);break
            self.buffer.extend(data)
        if self.headers:
            self.remaining -= count
            if self.remaining < 0:raise ValueError('HTTP headers too large')
            if self.clock() >= self.deadline:raise TimeoutError('HTTP header deadline')
        result=bytes(self.buffer[:count]);del self.buffer[:count]
        return result

    def read1(self,size=-1):
        if self.buffer:
            count=len(self.buffer) if size < 0 else min(size,len(self.buffer))
            result=bytes(self.buffer[:count]);del self.buffer[:count]
            return result
        return self.stream.read1(size)

    def close(self):
        self.stream.close()


class BoundedHTTPServer(ThreadingHTTPServer):
    """Reject excess sockets without queuing unbounded threads.

    Two finite handler pools keep ordinary slow operations from consuming all
    handlers for status/cancel. Header-stage saturation can still reject any
    client; socket deadlines bound that occupation, not cancellation latency.
    """
    daemon_threads=True
    request_queue_size=16

    def __init__(self,*args,max_connections=32,ordinary_handlers=8,control_handlers=8,**kwargs):
        self.connections=threading.BoundedSemaphore(max_connections)
        self.ordinary=threading.BoundedSemaphore(ordinary_handlers)
        self.control=threading.BoundedSemaphore(control_handlers)
        super().__init__(*args,**kwargs)

    def process_request(self,request,client_address):
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request);return
        try:super().process_request(request,client_address)
        except BaseException:
            self.connections.release();raise

    def process_request_thread(self,request,client_address):
        try:super().process_request_thread(request,client_address)
        finally:self.connections.release()

    def handler_budget(self,method,path):
        control=(method=='GET' and path in ('/api/v1/status','/api/v1/requests/status')) or (
            method=='POST' and path in ('/api/v1/cancel','/api/v1/preparation/cancel',
                                       '/api/v1/requests/status','/api/v1/requests/revoke'))
        return self.control if control else self.ordinary
