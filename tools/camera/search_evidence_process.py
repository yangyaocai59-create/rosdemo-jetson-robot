"""Run bounded photo encoding in an independently cancellable process.

The owner must keep spinning ROS and checking its safety guards while waiting,
and call ``cancel`` from its cleanup path if this job is still running.
"""
from dataclasses import asdict, is_dataclass
import json
import os
from pathlib import Path
import signal
import selectors
import struct
import subprocess
import sys
import threading
import time


class EvidenceWriteError(RuntimeError):
    pass


class EvidenceWriteJob:
    def __init__(self, output_root, confirmation, frame, *, map_target_position=None,
                 position_unavailable_reason='not_computed_for_visual_evidence',
                 timeout_s=8.0, worker_path=None):
        if frame is None:
            raise ValueError('EVIDENCE_IMAGE_MISSING')
        if not 0 < timeout_s <= 120:
            raise ValueError('invalid evidence write timeout')
        self.output_root = str(Path(output_root).expanduser())
        self.confirmation = asdict(confirmation) if is_dataclass(confirmation) else dict(confirmation)
        self.frame = frame
        self.map_target_position = map_target_position
        self.position_unavailable_reason = position_unavailable_reason
        self.timeout_s = float(timeout_s)
        self.worker_path = str(worker_path or Path(__file__).resolve())
        self.process = None
        self._completed = threading.Event()
        self._result = None
        self._error = None
        self._cancel_reason = None
        self._deadline = None
        self._io_thread = None
        self._result_lock = threading.Lock()
        self._result_claimed = False
        self._cancel_event = threading.Event()
        self._cleanup_error = None

    def start(self):
        if self.process is not None:
            raise RuntimeError('evidence job already started')
        # A sole reaper keeps the leader's PID reserved until group cleanup.
        # Auto-reaping SIGCHLD would break that identity guarantee.
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            raise RuntimeError('evidence writer requires default SIGCHLD handling')
        f = self.frame
        if len(f.data) > 64 * 1024 * 1024:
            raise ValueError('evidence image exceeds worker limit')
        header = {
            'output_root': self.output_root, 'confirmation': self.confirmation,
            'frame': {'stamp_ns': f.stamp_ns, 'frame_id': f.frame_id, 'width': f.width,
                      'height': f.height, 'step': f.step, 'encoding': f.encoding,
                      'motion_state': f.motion_state, 'data_size': len(f.data)},
            'map_target_position': self.map_target_position,
            'position_unavailable_reason': self.position_unavailable_reason,
        }
        header_bytes = json.dumps(header, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(header_bytes) > 1024 * 1024:
            raise ValueError('evidence metadata exceeds worker limit')
        payload = struct.pack('!I', len(header_bytes)) + header_bytes + f.data
        env = dict(os.environ)
        for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
            env[key] = '1'
        self.process = subprocess.Popen(
            [sys.executable, self.worker_path, '--worker'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, env=env)
        self._deadline = time.monotonic() + self.timeout_s
        self._io_thread = threading.Thread(target=self._collect, args=(payload,),
                                           name='evidence-writer-io', daemon=True)
        try:self._io_thread.start()
        except BaseException:
            # No collector exists yet, so this is still the sole owner/reaper.
            try:
                os.killpg(self.process.pid,signal.SIGKILL)
                self.process.wait(timeout=2)
            except Exception as exc:
                self._cleanup_error='evidence startup cleanup unconfirmed: '+type(exc).__name__
            finally:
                for stream in (self.process.stdin,self.process.stdout,self.process.stderr):stream.close()
                self._error='evidence collector failed to start'
                self._completed.set()
            raise
        return self

    def _exchange(self, payload):
        """Own all pipe I/O, group signals and reaping for this child.

        No caller may poll/wait this process before done(). WNOWAIT leaves an
        exited leader unreaped, so its PID cannot become another group's ID.
        The worker must not escape its session or install an external reaper.
        Output and cleanup waiting are bounded; cleanup failure stays explicit.
        """
        process = self.process
        stdout, stderr = bytearray(), bytearray()
        offset = 0
        signalled = False
        identity_lost = False
        drain_deadline = None
        def signal_owned_group():
            nonlocal signalled, drain_deadline
            if signalled or identity_lost:return
            # No wait()/poll()/communicate() has reaped the leader yet.
            try:os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:pass
            signalled = True
            drain_deadline = time.monotonic() + 2.0
        try:
            with selectors.DefaultSelector() as selector:
                for stream, mode in ((process.stdin, selectors.EVENT_WRITE),
                                     (process.stdout, selectors.EVENT_READ),
                                     (process.stderr, selectors.EVENT_READ)):
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, mode)
                while True:
                    now = time.monotonic()
                    try:exited = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                    except ChildProcessError:
                        identity_lost=True
                        self._cleanup_error='evidence leader was reaped outside its owner'
                        raise
                    if self._cancel_event.is_set() or now >= self._deadline:
                        signal_owned_group()
                    if exited is not None:signal_owned_group()
                    if not selector.get_map() and exited is not None:break
                    if drain_deadline is not None and now >= drain_deadline:
                        self._cleanup_error='evidence pipes remain open after group cleanup'
                        raise TimeoutError('evidence pipes did not close after cleanup')
                    for key, mode in selector.select(.05):
                        stream = key.fileobj
                        if mode == selectors.EVENT_WRITE:
                            try:
                                count = os.write(stream.fileno(), memoryview(payload)[offset:offset+65536])
                                offset += count
                            except BrokenPipeError:
                                offset = len(payload)
                            except BlockingIOError:
                                continue
                            if offset >= len(payload):
                                selector.unregister(stream);stream.close()
                        else:
                            try:chunk = os.read(stream.fileno(), 65536)
                            except BlockingIOError:continue
                            if not chunk:
                                selector.unregister(stream);stream.close();continue
                            target = stdout if stream is process.stdout else stderr
                            limit = 1024*1024 if stream is process.stdout else 64*1024
                            if len(target)+len(chunk) > limit:
                                raise ValueError('evidence worker output exceeds limit')
                            target.extend(chunk)
        finally:
            try:
                signal_owned_group()
                process.wait(timeout=2)
            except Exception as exc:
                self._cleanup_error = 'evidence process cleanup unconfirmed: '+type(exc).__name__
                raise
            finally:
                for stream in (process.stdin,process.stdout,process.stderr):
                    stream.close()
        return bytes(stdout), bytes(stderr)

    def _collect(self, payload):
        result = None
        error = None
        try:
            stdout, stderr = self._exchange(payload)
            if self.process.returncode != 0:
                error = 'evidence worker failed: ' + stderr.decode('utf-8', 'replace')[-1000:].strip()
                if not stderr:
                    error += f' (exit {self.process.returncode})'
            else:
                response = json.loads(stdout.decode('utf-8'))
                if not isinstance(response, dict) or response.get('ok') is not True:
                    error = 'evidence worker failed: ' + str(response.get('error', 'invalid response') if isinstance(response, dict) else 'invalid response')
                else:
                    result = response['result']
        except Exception as exc:
            error = 'evidence worker communication failed: ' + repr(exc)
        finally:
            with self._result_lock:
                # Even an already-exited child can still have an IO thread
                # collecting its result. The deadline applies until IO has
                # completed; cancellation can invalidate it until claimed.
                if self._cancel_reason:
                    error = self._cancel_reason
                elif time.monotonic() >= self._deadline:
                    error = 'evidence write timed out'
                self._result = result if error is None else None
                self._error = error
                self._completed.set()

    def done(self):
        return self._completed.is_set()

    def cancel(self, reason='evidence write cancelled'):
        """Invalidate success and notify the sole I/O/reaper thread."""
        with self._result_lock:
            if self.process is None or self._result_claimed:
                return
            if self._cancel_reason is None:
                self._cancel_reason = reason
            self._cancel_event.set()
            if self._completed.is_set():
                self._error = self._cancel_reason
                self._result = None
                return

    def cancel_and_wait(self, timeout=5.0):
        self.cancel()
        if self._io_thread is not None:self._io_thread.join(timeout)
        self.ensure_cleanup()

    def ensure_cleanup(self):
        if not self.done() or self._cleanup_error:
            raise RuntimeError(self._cleanup_error or 'evidence cleanup still pending')

    def enforce_timeout(self):
        if self.process is not None and not self.done() and time.monotonic() >= self._deadline:
            self.cancel('evidence write timed out')
            return True
        return False

    def result(self):
        with self._result_lock:
            if not self._completed.is_set():
                raise RuntimeError('evidence worker has not completed')
            self._result_claimed = True
            if self._error:
                raise EvidenceWriteError(self._error)
            return self._result


def _read_exact(stream, size):
    out = bytearray()
    while len(out) < size:
        part = stream.read(size - len(out))
        if not part:
            raise EOFError('truncated evidence input')
        out.extend(part)
    return bytes(out)


def _worker():
    try:
        raw_size = _read_exact(sys.stdin.buffer, 4)
        size = struct.unpack('!I', raw_size)[0]
        if not 0 < size <= 1024 * 1024:
            raise ValueError('invalid metadata size')
        header = json.loads(_read_exact(sys.stdin.buffer, size))
        attrs = header['frame']
        image_size = attrs.pop('data_size')
        if type(image_size) is not int or not 0 < image_size <= 64 * 1024 * 1024:
            raise ValueError('invalid image size')
        from search_evidence_buffer import EvidenceImage
        from search_evidence_writer import save_evidence
        import cv2
        cv2.setNumThreads(1)
        frame = EvidenceImage(data=_read_exact(sys.stdin.buffer, image_size), **attrs)
        result = save_evidence(header['output_root'], header['confirmation'], frame,
                               map_target_position=header.get('map_target_position'),
                               position_unavailable_reason=header.get('position_unavailable_reason'))
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False, allow_nan=False))
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))


if __name__ == '__main__':
    if sys.argv[1:] != ['--worker']:
        raise SystemExit('internal evidence worker only')
    _worker()
