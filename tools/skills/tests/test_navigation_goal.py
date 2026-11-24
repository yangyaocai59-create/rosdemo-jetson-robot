import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from navigation_goal import GoalBusy, NavigationGoalLedger


def test_cancel_before_acceptance_is_remembered_and_cannot_prove_stop():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    ledger.begin(*key)
    assert ledger.request_cancel(*key)
    assert ledger.snapshot()['next_action'] == 'await_submission'
    assert ledger.submission_result(*key, True)
    assert ledger.snapshot()['next_action'] == 'cancel_exact_goal'
    assert ledger.cancel_result(*key, True)
    state = ledger.snapshot()
    assert state['next_action'] == 'await_terminal' and not state['navigation_terminal']
    assert state['stopped_verified'] is None and state['handoff_clear'] is False
    with pytest.raises(GoalBusy): ledger.begin('task-b', 'skill-b', 'goal-b')
    assert ledger.terminal(*key, 5)
    state = ledger.snapshot()
    assert state['navigation_result'] == 'cancelled'
    assert state['stopped_verified'] is None and state['task_success_proven'] is False


def test_cancel_after_success_does_not_rewrite_existing_terminal():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    ledger.begin(*key); ledger.submission_result(*key, True)
    assert ledger.terminal(*key, 4)
    assert not ledger.request_cancel(*key)
    assert ledger.terminal(*key, 4)
    assert not ledger.terminal(*key, 5)
    assert ledger.snapshot()['navigation_result'] == 'succeeded'
    assert ledger.snapshot()['stopped_verified'] is None


def test_success_after_cancel_is_only_navigation_evidence():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    ledger.begin(*key); ledger.submission_result(*key, True)
    ledger.request_cancel(*key); ledger.terminal(*key, 4)
    state = ledger.snapshot()
    assert state['navigation_result'] == 'succeeded'
    assert state['navigation_succeeded_before_cancel'] is False
    assert state['task_success_proven'] is False and state['stopped_verified'] is None


def test_late_callback_cannot_change_new_goal_or_wrong_identity():
    ledger = NavigationGoalLedger(); old = ('task-a', 'skill-a', 'goal-a'); new = ('task-b', 'skill-b', 'goal-b')
    ledger.begin(*old); ledger.submission_result(*old, True); ledger.terminal(*old, 6)
    ledger.begin(*new); ledger.submission_result(*new, True)
    for key in (old, ('task-a', 'skill-b', 'goal-b'), ('task-b', 'skill-a', 'goal-b'), ('task-b', 'skill-b', 'goal-a')):
        assert not ledger.request_cancel(*key)
        assert not ledger.terminal(*key, 5)
    assert ledger.snapshot()['identity'] == new
    assert ledger.snapshot()['state'] == 'active' and not ledger.snapshot()['cancel_requested']
    ledger.terminal(*new, 4)
    with pytest.raises(ValueError): ledger.begin('task-c', 'skill-c', 'goal-b')


def test_submission_timeout_is_not_rejection_and_late_acceptance_must_cancel():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    ledger.begin(*key); ledger.submission_timeout(*key); ledger.request_cancel(*key)
    assert ledger.snapshot()['next_action'] == 'resolve_submission'
    with pytest.raises(GoalBusy): ledger.begin('task-b', 'skill-b', 'goal-b')
    assert ledger.submission_result(*key, True)
    assert ledger.snapshot()['next_action'] == 'cancel_exact_goal'
    assert ledger.terminal(*key, 4)  # terminal is genuine, never stop evidence
    assert ledger.snapshot()['stopped_verified'] is None


def test_cancel_rejected_waits_for_terminal_and_rejection_is_not_stop():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    ledger.begin(*key); ledger.submission_result(*key, True); ledger.request_cancel(*key)
    assert ledger.cancel_result(*key, False)
    assert ledger.snapshot()['next_action'] == 'await_terminal'
    assert ledger.snapshot()['navigation_terminal'] is False
    assert ledger.terminal(*key, 6) and ledger.snapshot()['stopped_verified'] is None
    other = ('task-b', 'skill-b', 'goal-b'); ledger.begin(*other)
    assert ledger.submission_result(*other, False)
    assert ledger.snapshot()['navigation_result'] == 'rejected'
    assert ledger.snapshot()['stopped_verified'] is None


def test_callback_race_never_changes_terminal_for_new_goal():
    ledger = NavigationGoalLedger(); old = ('task-a', 'skill-a', 'goal-a'); new = ('task-b', 'skill-b', 'goal-b')
    ledger.begin(*old); ledger.submission_result(*old, True); ledger.terminal(*old, 4)
    ledger.begin(*new); ledger.submission_result(*new, True)
    barrier = threading.Barrier(2)
    def late():
        barrier.wait()
        for _ in range(100): ledger.terminal(*old, 5)
    worker = threading.Thread(target=late); worker.start(); barrier.wait()
    assert ledger.terminal(*new, 4)
    worker.join()
    assert ledger.snapshot()['identity'] == new and ledger.snapshot()['terminal_status'] == 4


def test_invalid_status_and_identity_are_not_terminal():
    ledger = NavigationGoalLedger(); key = ('task-a', 'skill-a', 'goal-a')
    with pytest.raises(ValueError): ledger.begin('', 'skill-a', 'goal-a')
    ledger.begin(*key); ledger.submission_result(*key, True)
    for value in (True, None, 0, 1, 2, 3):
        with pytest.raises(ValueError): ledger.terminal(*key, value)
    assert ledger.snapshot()['state'] == 'active'
