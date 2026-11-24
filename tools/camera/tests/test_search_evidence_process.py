from pathlib import Path
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from search_evidence_buffer import EvidenceBuffer
from search_evidence_process import EvidenceWriteError, EvidenceWriteJob
from test_search_evidence import confirmation, image


def job_input():
    first, second = 10_000_000_000, 10_100_000_000
    cache = EvidenceBuffer()
    cache.receive(image(second), second)
    cache.pin([first, second])
    return confirmation(first, second), cache.get_pinned([second])


def wait_job(job, timeout=6):
    deadline = time.monotonic() + timeout
    while not job.done() and time.monotonic() < deadline:
        job.enforce_timeout()
        time.sleep(.01)
    assert job.done(), 'worker failed to terminate'


def test_worker_writes_exact_evidence(tmp_path):
    confirmation_data, frame = job_input()
    job = EvidenceWriteJob(tmp_path, confirmation_data, frame).start()
    wait_job(job)
    result = job.result()
    assert result['source_stamp_ns'] == frame.stamp_ns
    assert (Path(result['saved']) / 'color.jpg').is_file()
    assert (Path(result['saved']) / 'metadata.json').is_file()
    assert job.process.poll() == 0


def test_worker_reports_write_failure(tmp_path):
    path = tmp_path / 'not_a_directory'
    path.write_text('occupied')
    confirmation_data, frame = job_input()
    job = EvidenceWriteJob(path, confirmation_data, frame).start()
    wait_job(job)
    with pytest.raises(EvidenceWriteError, match='evidence worker failed'):
        job.result()
    assert path.read_text() == 'occupied'


def test_worker_timeout_kills_only_owned_process_group(tmp_path):
    worker = tmp_path / 'slow_worker.py'
    worker.write_text('import time\ntime.sleep(30)\n')
    confirmation_data, frame = job_input()
    job = EvidenceWriteJob(tmp_path, confirmation_data, frame,
                           timeout_s=.1, worker_path=worker).start()
    wait_job(job)
    with pytest.raises(EvidenceWriteError, match='timed out'):
        job.result()
    assert job.process.poll() is not None


class ExitedWorkerWithPendingIO:
    """Pretend the leader exited while its captured output is still pending."""
    pid = 123
    returncode = 0

    def __init__(self):
        self.release = threading.Event()

    def poll(self):
        return 0

    def communicate(self, payload):
        assert self.release.wait(2)
        return b'{"ok":true,"result":{"saved":"example"}}', b''


def pending_collector(tmp_path, timeout_s=1):
    confirmation_data, frame = job_input()
    job = EvidenceWriteJob(tmp_path, confirmation_data, frame, timeout_s=timeout_s)
    job.process = ExitedWorkerWithPendingIO()
    job._exchange = job.process.communicate
    job._deadline = time.monotonic() + timeout_s
    job._io_thread = threading.Thread(target=job._collect, args=(b'{}',))
    job._io_thread.start()
    return job


def test_cancel_after_child_exit_invalidates_uncollected_result(tmp_path, monkeypatch):
    job = pending_collector(tmp_path)
    monkeypatch.setattr('search_evidence_process.os.killpg',
                        lambda *args: pytest.fail('must not signal reaped child group'))
    job.cancel()
    job.process.release.set()
    job._io_thread.join(2)
    assert job.done()
    with pytest.raises(EvidenceWriteError, match='cancelled'):
        job.result()


def test_cancel_after_collection_but_before_claim_invalidates_success(tmp_path):
    job = pending_collector(tmp_path)
    job.process.release.set()
    job._io_thread.join(2)
    assert job.done()
    job.cancel()
    with pytest.raises(EvidenceWriteError, match='cancelled'):
        job.result()


def test_late_collected_success_is_rejected_even_without_timeout_poll(tmp_path):
    job = pending_collector(tmp_path, timeout_s=.01)
    time.sleep(.03)
    job.process.release.set()
    job._io_thread.join(2)
    with pytest.raises(EvidenceWriteError, match='timed out'):
        job.result()


def test_result_can_be_claimed_after_deadline_if_io_finished_in_time(tmp_path):
    job = pending_collector(tmp_path, timeout_s=.2)
    job.process.release.set()
    job._io_thread.join(1)
    assert job.done()
    time.sleep(.21)
    assert job.result()['saved'] == 'example'


def test_claimed_success_is_not_retroactively_revoked(tmp_path):
    job = pending_collector(tmp_path)
    job.process.release.set()
    job._io_thread.join(2)
    assert job.result()['saved'] == 'example'
    job.cancel()
    assert job.result()['saved'] == 'example'


def test_sole_reaper_cleans_inherited_pipes_before_reaping_leader(tmp_path, monkeypatch):
    worker=tmp_path/'fork_worker.py'
    worker.write_text('import os,time\n'
                      'child=os.fork()\n'
                      'if child==0:\n time.sleep(30)\n os._exit(0)\n'
                      'os.write(1,b\'{"ok":true,"result":{"saved":"test"}}\')\n'
                      'os._exit(0)\n')
    actual_killpg=os.killpg
    calls=[]
    def guarded_signal(pid,sig):
        # The PID is still our child (running or zombie) at every group signal.
        os.waitid(os.P_PID,pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
        calls.append(threading.current_thread().name)
        return actual_killpg(pid,sig)
    monkeypatch.setattr('search_evidence_process.os.killpg',guarded_signal)
    confirmation_data,frame=job_input()
    job=EvidenceWriteJob(tmp_path,confirmation_data,frame,worker_path=worker).start()
    wait_job(job,timeout=4)
    assert job.result()['saved']=='test'
    assert calls==['evidence-writer-io']
    # Calling cleanup after completion must never signal a recycled group ID.
    job.cancel_and_wait()
    assert len(calls)==1


def test_worker_output_is_bounded_and_cleanup_finishes(tmp_path):
    worker=tmp_path/'noisy_worker.py'
    worker.write_text('import os,time\nos.write(1,b"x"*(2*1024*1024))\ntime.sleep(30)\n')
    confirmation_data,frame=job_input()
    job=EvidenceWriteJob(tmp_path,confirmation_data,frame,worker_path=worker).start()
    wait_job(job)
    with pytest.raises(EvidenceWriteError,match='output exceeds limit'):job.result()
    job.cancel_and_wait()
    assert job.process.poll() is not None


def test_outer_capture_cleanup_uses_job_owner(tmp_path):
    from search_cleanup import terminate_capture
    worker=tmp_path/'waiting_worker.py'
    worker.write_text('import time\ntime.sleep(30)\n')
    confirmation_data,frame=job_input()
    job=EvidenceWriteJob(tmp_path,confirmation_data,frame,worker_path=worker).start()
    terminate_capture(job,signal_group=lambda *args:pytest.fail('outer cleanup must not signal or reap'))
    assert job.done()
    with pytest.raises(EvidenceWriteError,match='cancelled'):job.result()
