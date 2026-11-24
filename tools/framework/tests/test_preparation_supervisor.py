from pathlib import Path
import sys
import threading
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.preparation_supervisor import PreparationSupervisor
from framework.lease_supervisor import LeaseSupervisor
from framework.motion_authority import MotionAuthority
from framework.authority_protocol import AuthorityError


def fixture(**kw):
    now=[10.];a=MotionAuthority('prep-robot','boot',clock=lambda:now[0])
    a.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='prep-robot',boot_id='boot',service_generation='manager',
        localization_epoch='epoch',release_id='release',policy_digest='policy')
    receipt=a.reserve('task',context,readiness_verified=True,source_session='source')
    seq=[0];ready=[False];cancelled=[];activations=[]
    def inputs():
        seq[0]+=1
        return dict(schema_version=1,task_id='task',context_digest=receipt['context_digest'],source_session='source',
            input_seq=seq[0],generated_monotonic_s=now[0],ready=True)
    def activate(r,next_sequence):
        a.activate(r,launch_receipt='launch',producer_quiescent=True)
        activations.append(next_sequence)
    args=dict(service_generation='manager',sample_inputs=inputs,execution_ready=lambda _:ready[0],
        manager_allows=lambda _:True,activate=activate,request_cancel=cancelled.append,clock=lambda:now[0])
    args.update(kw)
    return now,a,receipt,PreparationSupervisor(a,receipt,**args),ready,cancelled,activations


def test_zero_reservation_can_initialize_longer_than_ttl_but_never_activates_from_pid_or_inputs_alone():
    now,a,r,s,ready,cancelled,activations=fixture()
    for _ in range(15):
        now[0]+=.1;s.tick()
        assert a.snapshot()['state']=='RESERVED' and a.snapshot()['command'] is None
    assert not activations and not cancelled
    ready[0]=True;now[0]+=.1;s.tick()
    assert a.snapshot()['state']=='ACTIVE' and s.finished and activations==[s.sequence]
    # Health sequence transfers explicitly instead of restarting at 1.
    value=dict(schema_version=1,task_id='task',context_digest=r['context_digest'],source_session='source',
        executor_seq=0,received_monotonic_s=now[0],ready=True)
    active=LeaseSupervisor(a,s.receipt,service_generation='manager',sample_health=lambda:value,
        manager_allows=lambda _:True,request_cancel=cancelled.append,clock=lambda:now[0],initial_sequence=s.sequence)
    active.tick();assert a.snapshot()['state']=='ACTIVE'


def test_initialization_deadline_cannot_be_extended_by_fresh_input_samples():
    now,a,r,s,ready,cancelled,_=fixture(timeout_s=.25)
    for _ in range(2):now[0]+=.1;s.tick()
    now[0]+=.1
    with pytest.raises(AuthorityError):s.tick()
    assert a.snapshot()['state']=='DRAINING' and cancelled==['task']


def test_expired_reservation_never_revives_from_late_initialization_tick():
    now,a,r,s,ready,cancelled,_=fixture();now[0]+=.6
    with pytest.raises(AuthorityError):s.tick()
    assert a.snapshot()['state']=='DRAINING' and cancelled==['task']


def test_cancel_does_not_wait_for_blocked_initialization_sampler_or_allow_late_activation():
    entered=threading.Event();release=threading.Event()
    def blocked():entered.set();assert release.wait(2);return {}
    now,a,r,s,ready,cancelled,activated=fixture(sample_inputs=blocked)
    def run():
        try:s.tick()
        except Exception:pass
    thread=threading.Thread(target=run);thread.start();assert entered.wait(1)
    try:
        s.close();assert a.snapshot()['state']=='DRAINING' and cancelled==['task']
    finally:release.set();thread.join(2)
    assert not thread.is_alive() and not activated


def test_activation_callback_cannot_claim_success_without_actual_active_state():
    now,a,r,s,ready,cancelled,_=fixture(activate=lambda *a:True)
    ready[0]=True
    with pytest.raises(AuthorityError,match='PREPARATION_ACTIVATION_UNCONFIRMED'):s.tick()
    assert a.snapshot()['state']=='DRAINING' and cancelled==['task']


def test_sample_created_during_callback_is_not_mistaken_for_future_data():
    now,a,r,s,ready,cancelled,_=fixture()
    original=s.sample
    def sample():now[0]+=.01;return original()
    s.sample=sample;s.tick()
    assert a.snapshot()['state']=='RESERVED' and not cancelled


def test_initialization_deadline_rechecked_after_sampler_returns():
    now,a,r,s,ready,cancelled,_=fixture(timeout_s=.1)
    original=s.sample
    def sample():now[0]+=.11;return original()
    s.sample=sample
    with pytest.raises(AuthorityError):s.tick()
    assert a.snapshot()['state']=='DRAINING' and cancelled==['task']


@pytest.mark.parametrize('ready_result', [True, False])
def test_slow_ready_probe_cannot_outlive_initialization_deadline(ready_result):
    now,a,r,s,ready,cancelled,activated=fixture(timeout_s=.1)
    def probe(_):
        now[0]+=.11
        return ready_result
    s.execution_ready=probe
    with pytest.raises(AuthorityError,match='PREPARATION_DEADLINE_OR_CLOCK'):
        s.tick()
    assert not activated and a.snapshot()['state']=='DRAINING'
    assert cancelled==['task']


def test_ready_probe_clock_regression_is_rejected_before_activation():
    now,a,r,s,ready,cancelled,activated=fixture()
    def probe(_):
        now[0]-=.01
        return True
    s.execution_ready=probe
    with pytest.raises(AuthorityError,match='PREPARATION_DEADLINE_OR_CLOCK'):
        s.tick()
    # MotionAuthority independently latches a regressed clock as FAULT_LOCKED.
    assert not activated and s.closed
    now[0]=10.
    assert a.snapshot()['state']=='FAULT_LOCKED'


def test_late_activation_completion_does_not_mark_preparation_finished():
    now,a,r,s,ready,cancelled,activated=fixture(timeout_s=.1)
    original=s.activate
    def activate(receipt,sequence):
        original(receipt,sequence)
        now[0]+=.11
    s.activate=activate;ready[0]=True
    with pytest.raises(AuthorityError,match='PREPARATION_DEADLINE_OR_CLOCK'):
        s.tick()
    assert not s.finished and a.snapshot()['state']=='DRAINING'
    assert cancelled==['task']


def test_authorization_revoked_during_ready_probe_cannot_activate():
    now,a,r,s,ready,cancelled,activated=fixture()
    allowed=[True];s.manager_allows=lambda _:allowed[0]
    def probe(_):allowed[0]=False;return True
    s.execution_ready=probe
    with pytest.raises(AuthorityError,match='MANAGER_AUTHORIZATION_REVOKED'):s.tick()
    assert not activated and a.snapshot()['state']=='DRAINING'


def test_final_manager_permission_cannot_extend_deadline():
    now,a,r,s,ready,cancelled,activated=fixture(timeout_s=.1)
    calls=[]
    def allows(_):
        calls.append(1)
        if len(calls)==2:now[0]+=.11
        return True
    s.manager_allows=allows;ready[0]=True
    with pytest.raises(AuthorityError,match='PREPARATION_DEADLINE_OR_CLOCK'):s.tick()
    assert not activated and a.snapshot()['state']=='DRAINING'
