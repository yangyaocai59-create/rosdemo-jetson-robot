"""Only temporary SQLite and thread fakes; no robot/runtime processes."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from framework.request_admission_candidate import AdmissionCoordinator, AdmissionUnavailable, ExecutionOutcome
from framework.request_tombstone_candidate import AuthenticatedCaller, TombstoneJournal


CALLER = AuthenticatedCaller('trusted-session')
OTHER = AuthenticatedCaller('another-session')
KEY = 'candidate-request-1234'


def make(tmp_path, callback=None):
    j = TombstoneJournal.create(tmp_path / 'journal.sqlite')
    return j, AdmissionCoordinator(j, callback or (lambda *_: True))


def test_revocation_before_delayed_submit_survives_restart(tmp_path):
    journal, admission = make(tmp_path)
    outcome = admission.revoke(CALLER, KEY)
    assert outcome.durable_revocation and not outcome.stop_confirmed
    calls = []
    restarted = AdmissionCoordinator(TombstoneJournal(journal.path), lambda *_: True)
    assert restarted.submit(CALLER, KEY, lambda t: calls.append(t))['admission'] == 'revoked'
    assert calls == []


def test_revocation_while_blocked_preflight_signals_registered_token(tmp_path):
    _, admission = make(tmp_path)
    entered, resume = Event(), Event()
    signals = []
    def execute(token):
        entered.set()
        assert resume.wait(3)
        if token.is_set():
            return ExecutionOutcome('preflight_cancelled', True)
        return ExecutionOutcome('would_launch', True)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(admission.submit, CALLER, KEY, execute)
        assert entered.wait(3)
        result = admission.revoke(CALLER, KEY)
        assert result.cancellation_required and result.cancellation_delivery == 'requested'
        assert not result.stop_confirmed
        resume.set()
        assert f.result()['result'] == 'preflight_cancelled'


def test_only_one_duplicate_claim_is_admitted(tmp_path):
    _, admission = make(tmp_path)
    entered, resume = Event(), Event()
    def execute(token):
        entered.set(); assert resume.wait(3)
        return ExecutionOutcome('done', True)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(admission.submit, CALLER, KEY, execute)
        assert entered.wait(3)
        second = pool.submit(admission.submit, CALLER, KEY, execute)
        assert second.result()['admission'] == 'duplicate'
        resume.set()
        assert first.result()['admission'] == 'admitted'


def test_foreign_caller_does_not_cancel_inflight(tmp_path):
    _, admission = make(tmp_path)
    entered, resume = Event(), Event()
    def execute(token):
        entered.set(); assert resume.wait(3)
        return ExecutionOutcome(token.is_set(), True)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(admission.submit, CALLER, KEY, execute)
        assert entered.wait(3)
        result = admission.revoke(OTHER, KEY)
        assert not result.cancellation_required
        resume.set()
        assert f.result()['result'] is False


def test_disk_failure_latches_admission_and_still_requests_cancel(tmp_path, monkeypatch):
    journal, admission = make(tmp_path)
    entered, resume = Event(), Event()
    def execute(token):
        entered.set(); assert resume.wait(3)
        return ExecutionOutcome(token.is_set(), True)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(admission.submit, CALLER, KEY, execute)
        assert entered.wait(3)
        monkeypatch.setattr(journal, 'revoke', lambda *a: (_ for _ in ()).throw(OSError('disk')))
        with pytest.raises(AdmissionUnavailable):
            admission.revoke(CALLER, KEY)
        resume.set()
        assert f.result()['result'] is True
    with pytest.raises(AdmissionUnavailable):
        admission.submit(CALLER, 'different-request-999', lambda _: None)


def test_cancel_callback_failure_does_not_claim_delivery_or_stop(tmp_path):
    _, admission = make(tmp_path, lambda *_: False)
    entered, resume = Event(), Event()
    def execute(token):
        entered.set(); assert resume.wait(3)
        return ExecutionOutcome(token.is_set(), True)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(admission.submit, CALLER, KEY, execute)
        assert entered.wait(3)
        outcome = admission.revoke(CALLER, KEY)
        assert outcome.durable_revocation and outcome.cancellation_required
        assert outcome.cancellation_delivery == 'unknown' and not outcome.stop_confirmed
        resume.set(); assert f.result()['result'] is True


def test_executor_exception_keeps_preparing_and_latches_new_admissions(tmp_path):
    journal, admission = make(tmp_path)
    def ambiguous(_):
        raise RuntimeError('child may have started')
    with pytest.raises(RuntimeError):
        admission.submit(CALLER, KEY, ambiguous)
    assert journal.revoke(CALLER, KEY)['cancel_required'] is True
    with pytest.raises(AdmissionUnavailable):
        admission.submit(CALLER, 'different-request-999', lambda _: None)


def test_invalid_request_does_not_lock_out_service(tmp_path):
    _, admission = make(tmp_path)
    with pytest.raises(ValueError):
        admission.revoke(CALLER, 'bad')
    result = admission.submit(CALLER, KEY, lambda _: ExecutionOutcome('done', True))
    assert result['result'] == 'done'
