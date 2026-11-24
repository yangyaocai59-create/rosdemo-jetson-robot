from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.phase_bound_source import PhaseBoundSource
from framework.motion_authority import MotionAuthority
from framework.authority_protocol import AuthorityError


def fixture():
    now=[10.];a=MotionAuthority('phase-robot','boot',clock=lambda:now[0])
    a.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='phase-robot',boot_id='boot',service_generation='manager',
                 localization_epoch='epoch',release_id='release',policy_digest='policy')
    r=a.reserve('task',context,readiness_verified=True,source_session='source')
    a.health(r,0,ready=True,context_digest=r['context_digest']);a.activate(r,launch_receipt='launch',producer_quiescent=True)
    source=PhaseBoundSource(a,r,raw_endpoint='raw',guarded_endpoint='guard',clock=lambda:now[0],wall_clock=lambda:now[0]+1000.)
    sequence=[0]
    def health(phase='OBSERVING',**kw):
        sequence[0]+=1
        value=dict(task_id='task',context_digest=r['context_digest'],source_session='source',
                   executor_seq=sequence[0],phase=phase,ready=True,generated_monotonic_s=now[0])
        value.update(kw);return value
    def proof():return dict(task_id='task',context_digest=r['context_digest'],source_session='source',
        received_monotonic_s=now[0],goal_ledger_idle=True,producer_zero=True,wheels_stopped=True)
    def stamp():return round((now[0]+1000.)*1e9)
    def renew():
        a.health(r,sequence[0],ready=True,context_digest=r['context_digest'])
        a.renew(r,sequence[0],service_generation='manager')
    return now,a,r,source,health,proof,stamp,renew


def test_observation_progress_can_hold_only_zero_without_refreshing_old_nav_command():
    now,a,r,s,h,p,stamp,renew=fixture()
    for _ in range(12):
        now[0]+=.05;s.observe_execution(h(),inputs_ready=True,quiescence=p());renew()
        s.guarded('guard',stamp(),linear=.15,angular=.4)
        assert a.snapshot()['command']['linear']==0. and a.snapshot()['command']['angular']==0.
    assert a.snapshot()['state']=='ACTIVE' and s.snapshot()['mode']=='HOLD'


def test_nonzero_requires_new_phase_raw_and_quiescence_then_observation_immediately_zeroes():
    now,a,r,s,h,p,stamp,renew=fixture()
    s.observe_execution(h(),inputs_ready=True,quiescence=p())
    now[0]+=.01;s.observe_execution(h('NAVIGATING'),inputs_ready=True)
    assert a.snapshot()['command']['linear']==0.
    # Buffered raw before this phase may be discarded but never authorized.
    s.raw('raw',round((1000.+10.)*1e9))
    s.guarded('guard',stamp(),linear=.15,angular=.4)
    assert a.snapshot()['command']['linear']==0.
    now[0]+=.01;s.raw('raw',stamp())
    now[0]+=.01;s.guarded('guard',stamp(),linear=.15,angular=.4)
    assert a.snapshot()['command']['linear']==.15
    old=s.source
    now[0]+=.01;s.observe_execution(h(),inputs_ready=True)
    assert a.snapshot()['command']['linear']==0.
    # A late old local source callback has neither output nor revoke power.
    now[0]+=.01
    old.guarded('guard',stamp(),linear=.15,angular=.4)
    old.retire('OLD_PHASE_ERROR')
    assert a.snapshot()['state']=='ACTIVE' and a.snapshot()['command']['linear']==0.


def test_zero_collision_output_may_wait_with_fresh_progress_but_stale_nonzero_cannot_resume():
    now,a,r,s,h,p,stamp,renew=fixture()
    s.observe_execution(h(),inputs_ready=True,quiescence=p())
    now[0]+=.01;s.observe_execution(h('NAVIGATING'),inputs_ready=True)
    now[0]+=.01;s.raw('raw',stamp());s.guarded('guard',stamp(),linear=.15,angular=.4)
    for _ in range(6):
        now[0]+=.05;s.observe_execution(h('NAVIGATING'),inputs_ready=True)
        s.guarded('guard',stamp(),linear=0.,angular=0.);renew()
    assert a.snapshot()['state']=='ACTIVE' and a.snapshot()['command']['linear']==0.
    now[0]+=.01
    with pytest.raises(AuthorityError):s.guarded('guard',stamp(),linear=.15,angular=.4)
    assert a.snapshot()['state']=='DRAINING'


@pytest.mark.parametrize('kind',['no_proof','old_proof','context','stale_health','wrong_publisher','inputs'])
def test_invalid_phase_conditions_revoke_instead_of_automatically_regranting(kind):
    now,a,r,s,h,p,stamp,renew=fixture()
    if kind=='no_proof':
        with pytest.raises(AuthorityError):s.observe_execution(h('NAVIGATING'),inputs_ready=True)
    elif kind=='old_proof':
        value=p();value['received_monotonic_s']=now[0]-1
        with pytest.raises(AuthorityError):s.observe_execution(h(),inputs_ready=True,quiescence=value)
    elif kind=='context':
        with pytest.raises(AuthorityError):s.observe_execution(h(context_digest='old'),inputs_ready=True)
    elif kind=='stale_health':
        with pytest.raises(AuthorityError):s.observe_execution(h(generated_monotonic_s=now[0]-.3),inputs_ready=True)
    elif kind=='wrong_publisher':
        s.observe_execution(h(),inputs_ready=True)
        with pytest.raises(AuthorityError):s.raw('old',stamp())
    else:
        with pytest.raises(AuthorityError):s.observe_execution(h(),inputs_ready=False)
    assert not s.snapshot()['valid'] and a.snapshot()['state']=='DRAINING'


def test_quiescing_zeroes_pending_cancel_and_requires_new_hold_proof_before_resume():
    now,a,r,s,h,p,stamp,renew=fixture()
    s.observe_execution(h(),inputs_ready=True,quiescence=p())
    now[0]+=.01;s.observe_execution(h('NAVIGATING'),inputs_ready=True)
    now[0]+=.01;s.raw('raw',stamp());s.guarded('guard',stamp(),linear=.15,angular=.4)
    old=s.source
    now[0]+=.01;s.observe_execution(h('QUIESCING'),inputs_ready=True)
    assert s.snapshot()['mode']=='QUIESCING' and s.quiescence_at is None
    assert a.snapshot()['command']['linear']==0.
    for _ in range(3):
        now[0]+=.05;s.observe_execution(h('QUIESCING'),inputs_ready=True);renew()
        s.raw('raw',stamp());s.guarded('guard',stamp(),linear=.15,angular=.4)
        assert a.snapshot()['command']['linear']==0. and a.snapshot()['command']['angular']==0.
    old.retire('LATE_CANCEL_CALLBACK')
    assert a.snapshot()['state']=='ACTIVE'
    now[0]+=.01;s.observe_execution(h(),inputs_ready=True)
    assert s.snapshot()['mode']=='HOLD' and s.quiescence_at is None
    now[0]+=.01;s.observe_execution(h(),inputs_ready=True,quiescence=p())
    now[0]+=.01;s.observe_execution(h('RETURNING'),inputs_ready=True)
    now[0]+=.01;s.raw('raw',stamp());s.guarded('guard',stamp(),linear=.1,angular=0.)
    assert a.snapshot()['command']['linear']==.1


@pytest.mark.parametrize('attempt',['direct_resume','fake_idle_proof'])
def test_quiescing_is_never_proof_of_idle(attempt):
    now,a,r,s,h,p,stamp,renew=fixture()
    s.observe_execution(h(),inputs_ready=True,quiescence=p())
    now[0]+=.01;s.observe_execution(h('QUIESCING'),inputs_ready=True)
    now[0]+=.01
    with pytest.raises(AuthorityError):
        if attempt=='direct_resume':s.observe_execution(h('NAVIGATING'),inputs_ready=True)
        else:s.observe_execution(h('QUIESCING'),inputs_ready=True,quiescence=p())
    assert a.snapshot()['state']=='DRAINING'
