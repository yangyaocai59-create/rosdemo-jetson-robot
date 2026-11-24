"""Mapping continuation is distinct from task finalization; no ROS/vehicle IO."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.mapping_execution import mapping_execution_observation as project
from framework.authority_protocol import AuthorityError
from framework.navigation_observation import from_transport_report
from skills.navigation_goal import NavigationGoalLedger


def navigation(ledger, count=0):
    return from_transport_report(dict(schema_version=1, task_id='mapping', closed=False,
        scope='task_local_action_identity', goal_count=count, current=ledger.snapshot(), errors=[],
        motion_authorization=False, stopped_verified=None, cross_process_ownership_proven=False))


def row(phase, nav=None, **kwargs):
    return project(phase, task_id='mapping', navigation=nav or navigation(NavigationGoalLedger()),
                   **dict(dict(ready=True, activated=True), **kwargs))


def test_initial_pause_requires_empty_ledger_and_no_autostart():
    assert row('PAUSED', activated=False)['phase'] == 'READY_PAUSED'
    assert row('PAUSED', activated=False, ready=False)['phase'] == 'INITIALIZING'
    for phase in ('WAITING_INPUTS', 'STARTING', 'EXPLORING'):
        with pytest.raises(AuthorityError):row(phase, activated=False)


def test_periodic_checkpoint_then_return_does_not_finalize_or_fake_terminal():
    ledger=NavigationGoalLedger();key=('mapping','navigate-1','ab'*16)
    ledger.begin(*key);ledger.submission_result(*key,True)
    live=navigation(ledger,1)
    assert row('PLANNING',live)['phase']=='NAVIGATING'  # Actual send precedes UI update.
    ledger.request_cancel(*key);ledger.cancel_result(*key,True)
    cancelling=navigation(ledger,1)
    for continuation in ('resume','return'):
        report=row('STOPPING',cancelling,after_save=continuation,stop_cause='PARTIAL')
        assert report['phase']=='QUIESCING' and report['navigation']['goal']['state']=='active'
        with pytest.raises(AuthorityError,match='UNRESOLVED_GOAL'):
            row('SAVING',cancelling,after_save=continuation)
    ledger.terminal(*key,5);terminal=navigation(ledger,1)
    assert row('SAVING',terminal,after_save='return')['phase']=='OBSERVING'
    assert row('STARTING',terminal)['phase']=='ARMING'
    ledger.begin('mapping','navigate-2','cd'*16)
    assert row('RETURN_PLANNING',navigation(ledger,2))['phase']=='RETURNING'


@pytest.mark.parametrize('phase', ['DONE','PARTIAL','FAULT','PAUSED'])
def test_terminal_and_operator_pause_revoke_without_requiring_fresh_inputs(phase):
    assert row(phase,ready=False)['phase']=='FINALIZING'
    assert row(phase,ready=False)['ready'] is False


def test_final_stop_and_fault_never_keep_task_renewing():
    for continuation,cause in [('final','DONE'),('resume','FAULT'),('return','FAULT')]:
        assert row('STOPPING',after_save=continuation,stop_cause=cause,ready=False)['phase']=='FINALIZING'
        assert row('SAVING',after_save=continuation,stop_cause=cause,ready=False)['phase']=='FINALIZING'


@pytest.mark.parametrize('change', [dict(activated=1),dict(ready=1),dict(after_save='unknown')])
def test_typed_projection(change):
    with pytest.raises(ValueError):row('EXPLORING',**change)


def test_stale_inputs_and_reopened_autostart_fail_closed():
    with pytest.raises(AuthorityError,match='INPUTS_UNAVAILABLE'):row('EXPLORING',ready=False)
    with pytest.raises(AuthorityError,match='AUTOSTART_FORBIDDEN'):row('WAITING_INPUTS')
