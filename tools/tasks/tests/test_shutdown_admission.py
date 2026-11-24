"""Shutdown admission races use temporary files and a fake executor only."""
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_manager import Conflict, Manager

REQUEST = {'task': 'find_bottle', 'allow_motion': True, 'request_id': 'shutdown-request'}


def test_shutdown_closes_admission_before_cancellation_can_block(tmp_path):
    entered, release, spawned, errors = threading.Event(), threading.Event(), [], []
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **k: spawned.append(True))
    original_cancel = manager.cancel_preparation

    def blocked_cancel(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return original_cancel(*args, **kwargs)

    manager.cancel_preparation = blocked_cancel
    def shutdown():
        try: manager.shutdown()
        except BaseException as exc: errors.append(exc)
    thread = threading.Thread(target=shutdown)
    thread.start()
    try:
        assert entered.wait(3)
        with pytest.raises(Conflict, match='关闭'):
            manager.start(REQUEST)
        assert not spawned
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive() and not errors


def test_shutdown_cancels_request_already_in_preflight(tmp_path):
    entered, release, spawned, errors = threading.Event(), threading.Event(), [], []
    def preflight(_):
        entered.set()
        assert release.wait(3)
        return {'ready': True}
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **k: spawned.append(True), preflight=preflight)
    def submit():
        try: manager.start(REQUEST)
        except BaseException as exc: errors.append(exc)
    thread = threading.Thread(target=submit)
    thread.start()
    assert entered.wait(3)
    manager.shutdown()
    release.set()
    thread.join(3)
    assert not thread.is_alive() and len(errors) == 1 and isinstance(errors[0], Conflict)
    assert not spawned


def test_shutdown_atomically_marks_existing_preparation_before_cancel_call(tmp_path):
    in_probe, release_probe, in_cancel, release_cancel = (threading.Event() for _ in range(4))
    spawned, errors = [], []
    def preflight(_):
        in_probe.set()
        assert release_probe.wait(3)
        return {'ready': True}
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **k: spawned.append(True), preflight=preflight)
    def submit():
        try: manager.start(REQUEST)
        except BaseException as exc: errors.append(exc)
    worker = threading.Thread(target=submit)
    worker.start()
    assert in_probe.wait(3)
    original_cancel = manager.cancel_preparation
    def delayed_cancel(*a, **kw):
        in_cancel.set()
        assert release_cancel.wait(3)
        return original_cancel(*a, **kw)
    manager.cancel_preparation = delayed_cancel
    shutdown = threading.Thread(target=manager.shutdown)
    shutdown.start()
    try:
        assert in_cancel.wait(3)
        assert manager.preparation_cancel.is_set()
        release_probe.set()
        worker.join(3)
        assert not worker.is_alive() and len(errors) == 1 and isinstance(errors[0], Conflict)
        assert not spawned
    finally:
        release_probe.set()
        release_cancel.set()
        worker.join(3)
        shutdown.join(3)
    assert not shutdown.is_alive()
