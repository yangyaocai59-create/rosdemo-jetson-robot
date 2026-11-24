"""Idle goal ledger + original source zeros + actual wheel samples required."""
from pathlib import Path
import sys
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from runtime.tests.test_control_observations import setup
from runtime.control_quiescence import ControlQuiescence
from framework.navigation_observation import from_transport_report
from skills.navigation_goal import NavigationGoalLedger


def fixture():
    store,binding,graph,values,mono,wall,advance,fresh=setup()
    fresh()
    for _ in range(6):advance(.1);fresh()
    ledger=NavigationGoalLedger();count=[0]
    def execution(_):
        navigation=from_transport_report(dict(schema_version=1,task_id='task',goal_count=count[0],
            current=ledger.snapshot(),errors=[],closed=False,scope='task_local_action_identity',
            motion_authorization=False,stopped_verified=None,cross_process_ownership_proven=False))
        return dict(schema_version=2,task_id='task',context_digest=binding['context_digest'],source_session='source',
            phase='OBSERVING',ready=True,generated_monotonic_s=mono[0],navigation=navigation)
    source=S(ready=lambda _:True,producer_zero=lambda _:True)
    port=ControlQuiescence(store,source_supplier=lambda _:source,execution_supplier=execution,clock=lambda:mono[0])
    return port,store,binding,ledger,count,source,mono,advance,fresh


def test_actual_cancel_ack_remains_blocked_until_terminal_and_independent_stop():
    p,s,b,ledger,count,source,mono,advance,fresh=fixture()
    assert p(b,10.)['goal_ledger_idle']
    count[0]=1;key=('task','navigate-1','ab'*16);ledger.begin(*key)
    ledger.submission_result(*key,True);ledger.request_cancel(*key);ledger.cancel_result(*key,True)
    assert p(b,10.) is None
    ledger.terminal(*key,5)
    assert p(b,10.)['wheels_stopped']
    # A new stop boundary requires new samples, not the previous quiet window.
    assert p(b,mono[0]) is None
    advance(.1);s.observe('wheels',[.1,0.,0.,0.],generated_monotonic_s=mono[0])
    for _ in range(6):advance(.1);fresh()
    assert p(b,10.) is None


def test_old_executor_sample_and_cached_phase_never_refresh_on_read():
    p,s,b,*rest=fixture();source=rest[2];mono=rest[3]
    old=p.execution_supplier(b);p.execution_supplier=lambda _:old
    assert p(b,10.) is not None
    advance,fresh=rest[4:]
    advance(.21);fresh()
    assert p(b,10.) is None


@pytest.mark.parametrize('missing',('producer','graph','wheels','execution'))
def test_no_single_fact_can_stand_in_for_complete_handoff(missing):
    p,s,b,ledger,count,source,mono,advance,fresh=fixture()
    if missing=='producer':source.producer_zero=lambda _:False
    elif missing=='graph':s.graph_time=None
    elif missing=='wheels':s.wheels.clear()
    else:p.execution_supplier=lambda _:None
    if missing=='graph':
        with pytest.raises(Exception,match='GRAPH_STALE'):p(b,10.)
    else:assert p(b,10.) is None


def test_slow_port_cannot_age_past_proof_window_and_still_authorize():
    p,s,b,ledger,count,source,mono,advance,fresh=fixture()
    def slow(_):advance(.21);fresh();return True
    source.producer_zero=slow
    assert p(b,10.) is None


def test_false_observing_phase_with_an_uncertain_submission_is_not_idle():
    p,s,b,ledger,count,source,mono,advance,fresh=fixture()
    count[0]=1;key=('task','navigate-1','ab'*16);ledger.begin(*key);ledger.submission_timeout(*key)
    assert p(b,10.) is None
