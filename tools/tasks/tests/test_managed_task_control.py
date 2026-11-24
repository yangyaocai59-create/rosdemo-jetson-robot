"""Same production Manager + inherited health + lease phases, inert executor."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import pytest
TOOLS=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TOOLS));sys.path.insert(0,str(TOOLS/'tasks'))
from task_manager import Manager
from managed_task_control import ManagedTaskControl
from framework.motion_authority import MotionAuthority


def fixture(tmp_path,monkeypatch):
    authority=MotionAuthority('composed-manager','boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='composed-manager',boot_id='boot',service_generation='manager',
        localization_epoch='epoch',release_id='release',policy_digest='policy')
    phasefile=tmp_path/'phase';phasefile.write_text('OBSERVING')
    ack=tmp_path/'ack';worker=tmp_path/'worker.py';holder={};cancels=[];sources=[];routers=[];seq=[0]
    worker.write_text('import os,sys,time\nfrom pathlib import Path\nsys.path.insert(0,'+repr(str(TOOLS))+')\n'
        'from framework.execution_health import ExecutionHealthSender\n'
        'idle=dict(schema_version=1,task_id=os.environ["ROSDEMO_TASK_ID"],goal_count=0,goal=None,closed=False,error_count=0)\n'
        's=ExecutionHealthSender.from_fd(int(os.environ["ROSDEMO_EXECUTOR_HEALTH_FD"]),expected_task_id=os.environ["ROSDEMO_TASK_ID"])\n'
        's.report("READY_PAUSED",ready=True,navigation=idle)\ns.wait_active()\nPath('+repr(str(ack))+').write_text("active")\n'
        'for _ in range(150):\n p=Path('+repr(str(phasefile))+').read_text().strip()\n'
        ' if p=="FINALIZING":\n  s.report(p,ready=False,navigation=idle)\n  time.sleep(.4)\n  break\n'
        ' s.report(p,ready=True,navigation=idle)\n time.sleep(.05)\n')
    launcher=tmp_path/'launcher.sh';launcher.write_text('#!/bin/bash\nexec /usr/bin/python3 '+repr(str(worker))+'\n')
    def inputs(binding):
        seq[0]+=1
        return dict(schema_version=1,task_id=binding['task_id'],context_digest=binding['context_digest'],
            source_session=binding['source_session'],input_seq=seq[0],generated_monotonic_s=time.monotonic(),ready=True)
    def proof(binding,since):
        return dict(task_id=binding['task_id'],context_digest=binding['context_digest'],source_session=binding['source_session'],
            received_monotonic_s=time.monotonic(),goal_ledger_idle=True,producer_zero=True,wheels_stopped=True)
    def cancel(task):cancels.append(task);holder['manager'].signal_task_cancel(task)
    control=ManagedTaskControl(authority,context_supplier=lambda:context,source_supplier=lambda:'source-session',
        output_supplier=lambda:dict(ready=True,authority_generation=authority.generation,boot_id='boot',
            publisher_endpoint='fake-final',received_monotonic_s=time.monotonic()),
        handoff_supplier=lambda *a:None,inputs_supplier=inputs,quiescence_supplier=proof,
        prepare_source=lambda binding,stop:sources.append(stop),source_ready=lambda _:True,
        source_endpoints=lambda _:dict(raw_endpoint='raw',guarded_endpoint='guard'),
        bind_source=lambda binding,router:routers.append(router),
        launch_receipt_supplier=lambda task:('launch-receipt' if (holder['manager'].current or {}).get('launch_state')=='permit_granted' else None),
        cancel_executor=cancel)
    manager=Manager(tmp_path/'state',tmp_path/'photos',launcher,preflight=lambda _:dict(ready=True),execution_guard=control)
    holder['manager']=manager
    return authority,control,manager,phasefile,ack,cancels,sources,routers


def wait(predicate):
    end=time.monotonic()+3
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.01)
    raise AssertionError('inert control composition deadline')


def close(manager,control):
    if control.task_id is not None:control.revoke(control.task_id)
    process=manager.process
    if process is not None:
        if process.poll() is None:process.terminate()
        process.wait(timeout=2)
    if manager.log:manager.log.close()
    manager.motion_ownership.close_without_release()


def test_original_manager_routes_prepared_mapper_without_legacy_bringup(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    gates=[];factory=m._gate_factory
    def gate(*args,**kwargs):
        value=factory(*args,**kwargs);gates.append(value);return value
    m._gate_factory=gate
    native=tmp_path/'room_mapper_managed'
    native.write_text('#!/bin/bash\nexec /usr/bin/python3 '+repr(str(tmp_path/'worker.py'))+'\n')
    native.chmod(0o700)
    # The original launcher must never run in this mode.
    m.launcher.write_text('#!/bin/bash\nexit 99\n')
    def supplied(receipt):
        assert receipt['task_id']==m.current['id'] and m.current['task']=='map_room'
        return dict(executable=str(native),execution_artifact=dict(kind='prepared_mapping',
            session_directory=m.current['directory'],session_sha256='a'*64,mapping_session_id='fixture-live-map'))
    c.execution_launch_supplier=supplied
    try:
        task=m.start(dict(task='map_room',allow_motion=True,new_map_confirmed=True,request_id='prepared-mapping'))['id']
        wait(lambda:ack.exists())
        assert a.snapshot()['state']=='ACTIVE'
        assert m.current['execution_entry']['kind']=='prepared_mapping'
        assert c.health_channel.execution_artifact==m.current['execution_entry']['artifact']
        assert len(gates)==1 and gates[0].argv==(str(native),)
        c.revoke(task);wait(lambda:m.process.poll() is not None)
    finally:close(m,c)


@pytest.mark.parametrize('problem',['no_target','wrong_directory','search_task','not_gated'])
def test_prepared_mapping_refuses_inconsistent_binding_without_fallback(tmp_path,monkeypatch,problem):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    def supplied(receipt):
        return dict(executable=str(tmp_path/'room_mapper_managed'),execution_artifact=dict(kind='prepared_mapping',
            session_directory=str(tmp_path/'wrong') if problem=='wrong_directory' else m.current['directory'],
            session_sha256='a'*64,mapping_session_id='fixture-live-map'))
    if problem!='no_target':c.execution_launch_supplier=supplied
    if problem=='not_gated':m.preexec_gate=False
    try:
        with pytest.raises(ValueError):m.start(dict(task='find_bottle' if problem=='search_task' else 'map_room',
            allow_motion=True,new_map_confirmed=True,request_id='invalid-prepared-mapping'))
        assert m.process is None and not ack.exists() and a.snapshot()['state']!='ACTIVE'
    finally:close(m,c)


def test_single_manager_initializes_active_health_and_holds_zero_then_finalizes_without_spurious_cancel(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    try:
        task=m.start(dict(task='find_bottle',allow_motion=True,request_id='composed-task'))['id']
        wait(lambda:ack.exists())
        wait(lambda:c.snapshot()['execution_phase']=='OBSERVING' and c.supervisor.sequence>c.initializer.sequence)
        assert a.snapshot()['state']=='ACTIVE' and a.snapshot()['command']['linear']==0.
        assert len(routers)==1 and not sources[0].is_set()
        assert c.initializer.finished and c.supervisor.sequence>c.initializer.sequence
        next_phase=phase.with_suffix('.next');next_phase.write_text('FINALIZING');next_phase.replace(phase)
        wait(lambda:a.snapshot()['state']=='DRAINING')
        assert sources[0].is_set() and not cancelled
        assert a.snapshot()['stopped_verified'] is None and c.task_id==task
    finally:close(m,c)


def test_cancel_during_blocked_independent_sampler_revokes_without_waiting(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    entered=threading.Event();release=threading.Event()
    original=c.inputs_supplier
    def blocked(binding):entered.set();assert release.wait(2);return original(binding)
    c.inputs_supplier=blocked
    try:
        task=m.start(dict(task='find_bottle',allow_motion=True,request_id='blocked-composed'))['id']
        assert entered.wait(1)
        began=time.monotonic();m.signal_task_cancel(task)
        assert time.monotonic()-began<.3 and a.snapshot()['state']=='DRAINING' and sources[0].is_set()
        release.set();wait(lambda:m.process.poll() is not None)
        assert not ack.exists() and not routers
    finally:release.set();close(m,c)


def test_newly_bad_input_cannot_use_preparations_earlier_healthy_snapshot(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    original=c.inputs_supplier;calls=[0]
    def inputs(binding):
        value=original(binding);calls[0]+=1
        if calls[0]>1:value['ready']=False
        return value
    c.inputs_supplier=inputs
    try:
        m.start(dict(task='find_bottle',allow_motion=True,request_id='activation-input-change'))
        wait(lambda:c.initializer.closed)
        assert a.snapshot()['state']=='DRAINING' and not routers and not ack.exists()
        assert sources[0].is_set() and c.initializer.error=='PREPARATION_INPUTS_INVALID'
    finally:close(m,c)


def test_slow_endpoint_discovery_cannot_reuse_earlier_quiescence(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    original=c.source_endpoints
    def delayed(binding):time.sleep(.25);return original(binding)
    c.source_endpoints=delayed
    try:
        m.start(dict(task='find_bottle',allow_motion=True,request_id='stale-handoff'))
        wait(lambda:c.initializer.closed)
        assert a.snapshot()['state']=='DRAINING' and not routers and not ack.exists()
        assert c.initializer.error=='CONTROL_INITIAL_HANDOFF_STALE'
    finally:close(m,c)


def test_old_supervisor_callback_cannot_poll_or_finalize_the_next_owner(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    original_receipt=None
    try:
        m.start(dict(task='find_bottle',allow_motion=True,request_id='old-callback'))
        wait(lambda:ack.exists() and c.supervisor is not None)
        supervisor=c.supervisor;supervisor.stop_renewing();old_callback=supervisor.sample
        original_receipt=dict(c.receipt);original_health=c.last_execution
        next_stop=threading.Event()
        with c.lock:
            c.receipt=dict(c.receipt,task_id='next-task',source_session='next-source',fence=c.receipt['fence']+1)
            c.source_stop=next_stop
        monkeypatch.setattr(c,'poll_execution_health',lambda _:pytest.fail('old callback polled next executor'))
        with pytest.raises(Exception,match='CONTROL_CALLBACK_OWNER_CHANGED'):old_callback()
        assert c.last_execution is original_health and not next_stop.is_set()
        assert c.allowed and not cancelled
    finally:
        if original_receipt is not None:
            with c.lock:c.receipt=original_receipt;c.source_stop=sources[0]
        close(m,c)


def test_revocation_sets_only_the_captured_source_stop_event(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    previous=None
    try:
        task=m.start(dict(task='find_bottle',allow_motion=True,request_id='captured-stop'))['id']
        wait(lambda:ack.exists())
        c.supervisor.stop_renewing();previous=c.source_stop;new_stop=threading.Event()
        revoke=a.revoke
        def delayed_owner_change(*args,**kwargs):
            result=revoke(*args,**kwargs)
            c.source_stop=new_stop
            return result
        monkeypatch.setattr(a,'revoke',delayed_owner_change)
        c.revoke(task)
        assert previous.is_set() and not new_stop.is_set()
    finally:
        if previous is not None:c.source_stop=previous
        close(m,c)


def test_single_manager_checkpoint_hold_gathers_proof_after_transition(tmp_path,monkeypatch):
    a,c,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    calls=[]
    original=c.quiescence_supplier
    try:
        m.start(dict(task='find_bottle',allow_motion=True,request_id='checkpoint-hold'))
        wait(lambda:ack.exists() and c.snapshot()['execution_phase']=='OBSERVING')
        def proof(binding,since):
            calls.append(routers[0].snapshot()['mode'])
            return original(binding,since)
        c.quiescence_supplier=proof
        next_phase=phase.with_suffix('.next');next_phase.write_text('QUIESCING');next_phase.replace(phase)
        wait(lambda:routers[0].snapshot()['mode']=='QUIESCING')
        assert a.snapshot()['state']=='ACTIVE' and a.snapshot()['command']['linear']==0.
        calls.clear()
        next_phase.write_text('OBSERVING');next_phase.replace(phase)
        wait(lambda:routers[0].snapshot()['mode']=='HOLD' and routers[0].quiescence_at is not None)
        assert calls and set(calls)=={'HOLD'}
        assert not cancelled and not sources[0].is_set() and a.snapshot()['state']=='ACTIVE'
    finally:close(m,c)
