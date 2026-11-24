import sys
import threading
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'src/rosdemo_localization_context'))
from framework.authority_protocol import AuthorityError
from framework.localization_epoch import LocalizationContextAuthority
from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator
from rosdemo_localization_context.endpoints import endpoint_plan,native_remappings
from rosdemo_localization_context.ros_adapter import NativeLocalizationPort


def ready(context):
    t=context.begin_change('initial_pose')
    context.apply(t,stopped_verified=True,producer_quiescent=True,operation=lambda:{})
    return context.verify(t,map_bundle_digest='map',publisher_session={'gid':'same'},
                          tf_fresh=True,alignment_confirmed=True)


def make(**kwargs):
    effects=[]
    context=LocalizationContextAuthority('boot',revoke=lambda _:effects.append('revoke'))
    old=ready(context);effects.clear()
    def stop(t):
        assert context.current()['state']=='WAITING_STOP'
        with pytest.raises(AuthorityError):context.require(old['context_id'])
        effects.append('stop')
        return dict(stopped_verified=True,producer_quiescent=True)
    def apply(op,payload):
        assert context.current()['state']=='APPLYING'
        effects.append(('native',op,payload))
        return {'memory_ack_verified':False}
    params=dict(stop_evidence=stop,apply_native=apply)
    params.update(kwargs)
    return context,LocalizationChangeCoordinator(context,**params),effects,old


@pytest.mark.parametrize('op',['initial_pose','load_map','reset','pause_measurements'])
def test_all_mutations_invalidate_before_forward_and_require_new_confirmation(op):
    ctx,gate,effects,old=make()
    row=gate.execute(op,{},request_id='request')
    assert effects==['revoke','stop',('native',op,{})]
    assert ctx.current()['state']=='VERIFYING' and row['state']=='VERIFYING'
    assert gate.execute(op,{},request_id='request')==row and len(effects)==3
    with pytest.raises(AuthorityError):gate.execute('reset',{},request_id='other')
    with pytest.raises(AuthorityError):gate.confirm('request','old-change',map_bundle_digest='map',
        publisher_session={'gid':'same'},tf_fresh=True,alignment_confirmed=True)
    final=gate.confirm('request',row['ticket']['change_id'],map_bundle_digest='map',
        publisher_session={'gid':'same'},tf_fresh=True,alignment_confirmed=True)
    assert final['context']['context_id']!=old['context_id']
    assert not final['context']['load_ack_verified']
    assert gate.execute(op,{},request_id='request')==final and len(effects)==3


def test_native_unknown_is_fault_and_never_retried_by_replay():
    def unknown(*a):raise RuntimeError('response lost')
    ctx,gate,_,old=make(apply_native=unknown)
    with pytest.raises(RuntimeError):gate.execute('reset',{},request_id='request')
    assert gate.execute('reset',{},request_id='request')['state']=='FAULT'
    with pytest.raises(AuthorityError):ctx.require(old['context_id'])
    with pytest.raises(AuthorityError):gate.execute('reset',{},request_id='new')
    with pytest.raises(AuthorityError):gate.execute('reset',{'different':True},request_id='request')


def test_stop_timeout_never_forwards():
    clock=[0.]
    def now():clock[0]+=.02;return clock[0]
    ctx,gate,effects,_=make(clock=now,stop_timeout_s=.01,
        stop_evidence=lambda _:dict(stopped_verified=False,producer_quiescent=True))
    with pytest.raises(AuthorityError,match='LOCALIZATION_STOP_TIMEOUT'):
        gate.execute('reset',{},request_id='request')
    assert effects==['revoke'] and ctx.current()['state']=='FAULT'


def test_true_stop_result_arriving_after_deadline_never_forwards():
    clock=[10.]
    def delayed(_):clock[0]+=.2;return dict(stopped_verified=True,producer_quiescent=True)
    ctx,gate,effects,_=make(clock=lambda:clock[0],stop_timeout_s=.1,stop_evidence=delayed)
    with pytest.raises(AuthorityError,match='LOCALIZATION_STOP_TIMEOUT'):
        gate.execute('reset',{},request_id='late-valid-stop')
    assert effects==['revoke'] and ctx.current()['state']=='FAULT'


def test_frozen_injected_clock_does_not_allow_unbounded_stop_wait():
    ctx,gate,effects,_=make(clock=lambda:10.,stop_timeout_s=.02,
        stop_evidence=lambda _:dict(stopped_verified=False,producer_quiescent=False))
    with pytest.raises(AuthorityError,match='LOCALIZATION_STOP_TIMEOUT'):
        gate.execute('reset',{},request_id='frozen-clock')
    assert effects==['revoke'] and ctx.current()['state']=='FAULT'


def test_clock_regression_during_supplier_cannot_apply_even_if_stop_is_true():
    clock=[10.]
    def regress(_):clock[0]-=1;return dict(stopped_verified=True,producer_quiescent=True)
    ctx,gate,effects,_=make(clock=lambda:clock[0],stop_evidence=regress)
    with pytest.raises(AuthorityError,match='LOCALIZATION_CLOCK_REGRESSED'):
        gate.execute('reset',{},request_id='regressed-collector')
    assert effects==['revoke'] and ctx.current()['state']=='FAULT'


def test_fault_during_native_callback_cannot_be_overwritten_by_late_success():
    context=LocalizationContextAuthority('boot',revoke=lambda _:None)
    ticket=context.begin_change('reset')
    def native():context.fail(ticket,'NATIVE_RESULT_UNKNOWN');return dict(memory_ack_verified=False)
    with pytest.raises(AuthorityError,match='LOCALIZATION_OPERATION_SUPERSEDED'):
        context.apply(ticket,stopped_verified=True,producer_quiescent=True,operation=native)
    assert context.current()['state']=='FAULT' and context.current()['reason_code']=='NATIVE_RESULT_UNKNOWN'


def test_close_while_stop_supplier_waits_never_forwards_or_confirms():
    entered=threading.Event();release=threading.Event();errors=[]
    def stop(_):entered.set();assert release.wait(2);return {'stopped_verified':True,'producer_quiescent':True}
    ctx,gate,effects,_=make(stop_evidence=stop)
    def execute():
        try:gate.execute('reset',{},request_id='request')
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=execute);worker.start();assert entered.wait(1)
    gate.close();release.set();worker.join(2)
    assert not worker.is_alive() and errors and ctx.current()['state']=='FAULT'
    assert effects==['revoke']
    with pytest.raises(AuthorityError):gate.execute('reset',{},request_id='request2')


def test_invalid_confirmation_cannot_make_context_ready():
    ctx,gate,_,_=make();row=gate.execute('reset',{},request_id='request')
    with pytest.raises(AuthorityError):gate.confirm('request',row['ticket']['change_id'],
        map_bundle_digest='map',publisher_session={'gid':'same'},tf_fresh=False,alignment_confirmed=True)
    assert ctx.current()['state']=='VERIFYING'


def test_mapping_revision_does_not_silently_change_context_mode_or_epoch():
    ctx,gate,_,_=make(mode='mapping');row=gate.execute('pause_measurements',{},request_id='request')
    final=gate.confirm('request',row['ticket']['change_id'],map_bundle_digest='map',
        publisher_session={'gid':'same'},tf_fresh=True,alignment_confirmed=True)
    context_id=final['context']['context_id']
    assert final['context']['mode']=='mapping'
    ctx.observe_map_revision('revision2')
    assert ctx.require(context_id)['map_revision']=='revision2'


@pytest.mark.parametrize('prefix',['','/','/x/','relative','/x//y','/x/2bad','/initialpose','/slam_toolbox'])
def test_invalid_private_endpoints_rejected(prefix):
    with pytest.raises(ValueError):endpoint_plan(prefix)


def test_plan_remaps_every_actual_mutation_and_leaves_readonly_services_alone():
    mappings=dict(native_remappings('/private_localization/session'))
    assert len(mappings)==4 and mappings['/initialpose']=='/private_localization/session/initial_pose'
    assert '/slam_toolbox/serialize_map' not in mappings
    assert all(v.startswith('/private_localization/session/') for v in mappings.values())


@pytest.mark.parametrize('value',[True,float('nan'),float('inf'),'1'])
def test_invalid_native_pose_rejected(value):
    with pytest.raises(ValueError):NativeLocalizationPort.pose(dict(frame='map',x=value,y=0,yaw=0))
