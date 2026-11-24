"""Bounded fixed subprocess provider; no credentials, tools, network or robot API.

Currently supports only the deterministic mock. A real model provider needs a
separate resource/dependency review; this wrapper never executes model code.
"""
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import threading
import time
from framework.authority_protocol import decode, encode

WORKER = Path(__file__).with_name('provider_worker.py')


class ProcessProvider:
    def __init__(self, *, timeout_s=2., max_output_bytes=16384):
        if type(timeout_s) not in (int, float) or not .01 <= timeout_s <= 30:
            raise ValueError('invalid provider timeout')
        if type(max_output_bytes) is not int or not 128 <= max_output_bytes <= 16384:
            raise ValueError('invalid output capacity')
        self.timeout = timeout_s
        self.maximum = max_output_bytes
        self.lock = threading.Lock()
        self.last_cleanup_verified = None

    def __call__(self, text, context, cancel):
        if not self.lock.acquire(blocking=False): raise RuntimeError('provider busy')
        child = None
        try:
            if cancel.is_set(): raise RuntimeError('provider cancelled')
            payload = encode({'text': text, 'context': context})
            # One atomic bounded pipe write: don't block before the deadline
            # loop on a provider that never reads a large request.
            if len(payload) > 4096:
                raise ValueError('provider request too large')
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(PYTHONNOUSERSITE='1', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
            child = subprocess.Popen([sys.executable, '-I', str(WORKER)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     env=env, start_new_session=True, close_fds=True)
            child.stdin.write(payload); child.stdin.close()
            deadline = time.monotonic()+self.timeout
            raw = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while True:
                    if cancel.is_set(): raise RuntimeError('provider cancelled')
                    remaining = deadline-time.monotonic()
                    if remaining <= 0: raise RuntimeError('provider timeout')
                    events = selector.select(min(.02, remaining))
                    if not events: continue
                    part = os.read(child.stdout.fileno(), min(4096, self.maximum+1-len(raw)))
                    if not part: break
                    raw.extend(part)
                    if len(raw) > self.maximum: raise RuntimeError('provider output too large')
            child.wait(timeout=max(.01, deadline-time.monotonic()))
            if child.returncode != 0 or cancel.is_set(): raise RuntimeError('provider failed')
            return decode(bytes(raw))
        finally:
            self.last_cleanup_verified = child is None
            if child is not None:
                if child.poll() is None: child.kill()
                try:
                    child.wait(timeout=.5)
                    self.last_cleanup_verified = True
                except subprocess.TimeoutExpired:
                    self.last_cleanup_verified = False
                if child.stdout: child.stdout.close()
                if child.stdin and not child.stdin.closed: child.stdin.close()
            # A residual process quarantines the provider instead of launching more.
            if self.last_cleanup_verified: self.lock.release()
