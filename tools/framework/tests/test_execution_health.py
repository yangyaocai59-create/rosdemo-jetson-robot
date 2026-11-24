from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.execution_health import ExecutionHealthChannel
from framework.authority_protocol import AuthorityError,encode
from framework.launch_permit import LaunchPermit

TOOLS=Path(__file__).resolve().parents[2]


@contextmanager
def running(channel,body):
    code=('import sys,time,os; sys.path.insert(0,'+repr(str(TOOLS))+'); '
          'from framework.execution_health import ExecutionHealthSender; '
          'sender=ExecutionHealthSender.from_fd('+str(channel.child_descriptor)+',expected_task_id="task"); '+body)
    process=subprocess.Popen([sys.executable,'-c',code],pass_fds=(channel.child_descriptor,),
        start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        channel.bind(process);yield process
    finally:
        channel.close()
        if process.poll() is None:process.terminate()
        process.wait(timeout=2)


def channel(**kw):return ExecutionHealthChannel(task_id='task',context_digest='context',source_session='source',**kw)


def read(ch):
    deadline=time.monotonic()+2
    while time.monotonic()<deadline:
        value=ch.poll()
        if value is not None:return value
        time.sleep(.005)
    raise AssertionError('inert executor did not report')


def test_inherited_socket_binds_kernel_pid_context_and_preserves_old_receive_time():
    ch=channel()
    with running(ch,'sender.report("READY_PAUSED",ready=True); time.sleep(5)') as process:
        value=read(ch)
        assert value['source_pid']==process.pid and value['executor_seq']==0
        time.sleep(.03)
        assert ch.poll()==value
        assert 'lease_id' not in value and 'manager_capability' not in value


def test_mapping_artifact_travels_only_in_bound_bootstrap(tmp_path):
    import json
    artifact=dict(kind='prepared_mapping',session_directory=str(tmp_path/'prepared'),
                  session_sha256='a'*64,mapping_session_id='mapping-session')
    ch=channel(require_navigation=True,execution_artifact=artifact)
    marker=tmp_path/'bootstrap.json'
    with running(ch,'import json; open('+repr(str(marker))+',"w").write(json.dumps(sender.bootstrap)); time.sleep(5)'):
        end=time.monotonic()+2
        while not marker.exists() and time.monotonic()<end:time.sleep(.005)
        assert json.loads(marker.read_text())['execution_artifact']==artifact
        assert ch.poll() is None  # Possession of a bootstrap is not a ready report.


@pytest.mark.parametrize('change',[dict(kind='search'),dict(session_directory='../wrong'),
    dict(session_directory='/tmp/../wrong'),dict(session_sha256='not-a-digest'),dict(mapping_session_id=False)])
def test_invalid_mapping_bootstrap_is_refused_before_socket_allocation(change):
    artifact=dict(kind='prepared_mapping',session_directory='/tmp/prepared',
                  session_sha256='a'*64,mapping_session_id='mapping-session')
    artifact.update(change)
    with pytest.raises(ValueError):channel(require_navigation=True,execution_artifact=artifact)


def test_mapping_bootstrap_cannot_use_legacy_health_protocol():
    with pytest.raises(ValueError,match='schema 2'):
        channel(execution_artifact=dict(kind='prepared_mapping',session_directory='/tmp/prepared',
                session_sha256='a'*64,mapping_session_id='mapping-session'))


def test_mapping_lifecycle_uses_actual_parent_ack_and_never_enables_early(tmp_path):
    from framework.motion_authority import MotionAuthority
    authority=MotionAuthority('mapping-robot','boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='mapping-robot',boot_id='boot',service_generation='manager',
                 localization_epoch='new-map',release_id='release',policy_digest='policy')
    receipt=authority.reserve('task',context,readiness_verified=True,source_session='source')
    artifact=dict(kind='prepared_mapping',session_directory=str(tmp_path/'session'),
                  session_sha256='a'*64,mapping_session_id='mapping-session')
    ch=ExecutionHealthChannel(task_id='task',context_digest=receipt['context_digest'],source_session='source',
                              require_navigation=True,execution_artifact=artifact)
    marker=tmp_path/'enabled';script=tmp_path/'worker.py'
    package=TOOLS.parent/'src/rosdemo_auto_mapping'
    script.write_text('''import sys,time
from pathlib import Path
from types import SimpleNamespace as S
sys.path[:0]=[sys.argv[1],sys.argv[2]]
from framework.execution_health import ExecutionHealthSender
from rosdemo_auto_mapping.managed_executor import ManagedMappingLifecycle
sender=ExecutionHealthSender.from_fd(int(sys.argv[3]),expected_task_id='task')
idle=dict(schema_version=1,task_id='task',goal_count=0,goal=None,closed=False,error_count=0)
class Mapper:
 task_id='task';_managed_execution=True;_managed_activated=False
 navigator=S(control_observation=lambda:idle)
 def execution_observation(self,*,activated):
  return dict(phase='ARMING' if activated else 'READY_PAUSED',ready=True,navigation=idle)
 def begin_start(self):
  if not self._managed_activated:raise RuntimeError('early enable')
  Path(sys.argv[4]).write_text('enabled after inherited ACK')
mapper=Mapper();life=ManagedMappingLifecycle(mapper,sender)
life.activate(time.sleep)
for _ in range(20):life.report();time.sleep(.05)
life.finalize();time.sleep(.2)
''')
    process=subprocess.Popen([sys.executable,'-I','-B',str(script),str(TOOLS),str(package),
        str(ch.child_descriptor),str(marker)],pass_fds=(ch.child_descriptor,),start_new_session=True,
        stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        ch.bind(process)
        assert read(ch)['phase']=='READY_PAUSED' and not marker.exists()
        authority.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
        authority.activate(receipt,launch_receipt='recorded-launch',producer_quiescent=True)
        ch.acknowledge_active(receipt,authority.snapshot())
        end=time.monotonic()+2;phases=set()
        while time.monotonic()<end:
            value=ch.poll()
            if value:phases.add(value['phase'])
            if 'FINALIZING' in phases:break
            time.sleep(.01)
        assert marker.exists() and {'ARMING','FINALIZING'}<=phases
        assert process.wait(timeout=2)==0
    finally:
        ch.close()
        if process.poll() is None:process.terminate();process.wait(timeout=2)
        process.stderr.close()


def test_queued_health_does_not_become_fresh_at_receive_time(tmp_path):
    marker=tmp_path/'sent';ch=channel(max_age_s=.01)
    with running(ch,'sender.report("OBSERVING",ready=True); open('+repr(str(marker))+',"w").close(); time.sleep(5)'):
        deadline=time.monotonic()+2
        while not marker.exists() and time.monotonic()<deadline:time.sleep(.005)
        assert marker.exists();time.sleep(.025)
        with pytest.raises(AuthorityError,match='EXECUTION_REPORT_INVALID'):ch.poll()
        assert not ch.valid


def test_other_process_group_cannot_report_even_when_it_inherits_a_socket_copy():
    ch=channel();forged=socket.socket(fileno=os.dup(ch.child_descriptor))
    try:
        with running(ch,'time.sleep(5)'):
            forged.sendall(encode(dict(schema_version=1,task_id='task',context_digest='context',source_session='source',
                executor_seq=0,phase='OBSERVING',ready=True,generated_monotonic_s=time.monotonic())))
            with pytest.raises(AuthorityError,match='EXECUTION_REPORT_INVALID'):ch.poll()
    finally:forged.close()


def test_duplicate_execution_sequence_invalidates_instead_of_renewing(tmp_path):
    marker=tmp_path/'sent';ch=channel()
    with running(ch,'sender.report("OBSERVING",ready=True); sender.sequence=0; sender.report("OBSERVING",ready=True); '
                    'open('+repr(str(marker))+',"w").close(); time.sleep(5)'):
        deadline=time.monotonic()+2
        while not marker.exists() and time.monotonic()<deadline:time.sleep(.005)
        assert marker.exists()
        with pytest.raises(AuthorityError):ch.poll()
        assert not ch.valid


def test_dead_executor_cannot_refresh_from_a_queued_valid_packet():
    ch=channel()
    with running(ch,'sender.report("OBSERVING",ready=True)') as process:
        process.wait(timeout=2)
        with pytest.raises(AuthorityError,match='EXECUTION_PROCESS_EXITED'):ch.poll()


def test_supported_preexec_gate_passes_health_fd_only_to_registered_child(tmp_path):
    ch=channel();script=tmp_path/'worker.py'
    script.write_text('import os,sys,time\nsys.path.insert(0,'+repr(str(TOOLS))+')\n'
        'from framework.execution_health import ExecutionHealthSender\n'
        's=ExecutionHealthSender.from_fd(int(os.environ["ROSDEMO_EXECUTOR_HEALTH_FD"]),expected_task_id="task")\n'
        's.report("READY_PAUSED",ready=True)\ntime.sleep(5)\n')
    launcher=tmp_path/'launcher.sh';launcher.write_text('#!/bin/bash\nexec /usr/bin/python3 '+repr(str(script))+'\n')
    gate=LaunchPermit(str(launcher),'search',time.monotonic_ns()+3_000_000_000)
    process=None
    try:
        env=dict(os.environ,ROSDEMO_EXECUTOR_HEALTH_FD=str(ch.child_descriptor))
        process=gate.spawn(env=env,stdout=subprocess.DEVNULL,pass_fds=(ch.child_descriptor,))
        ch.bind(process)
        assert ch.poll() is None and gate.grant()
        assert read(ch)['source_pid']==process.pid
    finally:
        gate.cancel();ch.close()
        if process is not None:
            if process.poll() is None:process.terminate()
            process.wait(timeout=2)


def test_executor_waits_for_matching_actual_activation_without_receiving_lease_secret(tmp_path):
    from framework.motion_authority import MotionAuthority
    a=MotionAuthority('health-robot','boot')
    a.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    ctx=dict(robot_id='health-robot',boot_id='boot',service_generation='manager',
             localization_epoch='epoch',release_id='release',policy_digest='policy')
    receipt=a.reserve('task',ctx,readiness_verified=True,source_session='source')
    ch=ExecutionHealthChannel(task_id='task',context_digest=receipt['context_digest'],source_session='source')
    marker=tmp_path/'ack'
    body=('sender.report("READY_PAUSED",ready=True); ack=sender.wait_active(); '
          'assert "lease_id" not in ack and "manager_capability" not in ack; '
          'open('+repr(str(marker))+',"w").write(ack["authority_generation"]); time.sleep(5)')
    with running(ch,body):
        read(ch)
        with pytest.raises(AuthorityError):ch.acknowledge_active(receipt,a.snapshot())
        assert not marker.exists()
        a.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
        a.activate(receipt,launch_receipt='launch',producer_quiescent=True)
        ch.acknowledge_active(receipt,a.snapshot())
        deadline=time.monotonic()+1
        while not marker.exists() and time.monotonic()<deadline:time.sleep(.005)
        assert marker.read_text()==a.generation
        with pytest.raises(AuthorityError):ch.acknowledge_active(receipt,a.snapshot())


def test_navigation_schema_is_negotiated_and_cancel_ack_remains_unresolved():
    idle=dict(schema_version=1,task_id='task',goal_count=0,goal=None,closed=False,error_count=0)
    pending=dict(idle,goal_count=1,goal=dict(invocation_id='navigate-1',goal_id='ab'*16,
        state='active',accepted=True,submission_uncertain=False,cancel_requested=True,
        cancel_accepted=True,terminal_status=None))
    ch=channel(require_navigation=True)
    with running(ch,'assert sender.bootstrap["schema_version"]==2; '
        'sender.report("READY_PAUSED",ready=True,navigation='+repr(idle)+'); '
        'sender.report("NAVIGATING",ready=True,navigation='+repr(pending)+'); time.sleep(5)'):
        deadline=time.monotonic()+1
        while time.monotonic()<deadline:
            row=ch.poll()
            if row is not None and row['executor_seq']==1:break
            time.sleep(.005)
        assert row['navigation']['goal']['state']=='active'
        from framework.navigation_observation import navigation_idle
        assert not navigation_idle(row['navigation'],'task')
        row['navigation']['goal']['state']='terminal'
        assert ch.poll()['navigation']['goal']['state']=='active'


def test_schema_one_cannot_silently_downgrade_controlled_navigation_health():
    ch=channel(require_navigation=True)
    body=('from framework.authority_protocol import encode; '
          'v={k:sender.bootstrap[k] for k in ("task_id","context_digest","source_session")}; '
          'v.update(schema_version=1,executor_seq=0,phase="READY_PAUSED",ready=True,generated_monotonic_s=time.monotonic()); '
          'sender.channel.sendall(encode(v)); time.sleep(5)')
    with running(ch,body):
        with pytest.raises(AuthorityError,match='EXECUTION_REPORT_INVALID'):read(ch)


def test_unresolved_goal_cannot_be_hidden_by_a_hold_phase_and_channel_stays_invalid():
    idle=dict(schema_version=1,task_id='task',goal_count=0,goal=None,closed=False,error_count=0)
    pending=dict(idle,goal_count=1,goal=dict(invocation_id='navigate-1',goal_id='ab'*16,
        state='submitting',accepted=False,submission_uncertain=True,cancel_requested=False,
        cancel_accepted=None,terminal_status=None))
    ch=channel(require_navigation=True)
    body=('from framework.authority_protocol import encode; '
          'sender.report("READY_PAUSED",ready=True,navigation='+repr(idle)+'); '
          'v={k:sender.bootstrap[k] for k in ("task_id","context_digest","source_session")}; '
          'v.update(schema_version=2,executor_seq=1,phase="CAPTURING",ready=True,'
          'generated_monotonic_s=time.monotonic(),navigation='+repr(pending)+'); '
          'sender.channel.sendall(encode(v)); time.sleep(5)')
    with running(ch,body):
        with pytest.raises(AuthorityError,match='EXECUTION_REPORT_INVALID'):read(ch)
        assert not ch.valid
        with pytest.raises(AuthorityError,match='EXECUTION_REPORT_INVALID'):ch.poll()


@pytest.mark.parametrize('descriptors',[(True,),([3],),(0,),(3,3),[3]])
def test_gate_rejects_invalid_extra_inherited_descriptors(tmp_path,descriptors):
    gate=LaunchPermit(str(tmp_path/'launcher.sh'),'search',time.monotonic_ns()+1_000_000_000)
    try:
        with pytest.raises(ValueError):gate.spawn(env={},stdout=subprocess.DEVNULL,pass_fds=descriptors)
    finally:gate.cancel()


def test_quiescing_requires_version_two_ledger_even_at_sender():
    from framework.execution_health import ExecutionHealthSender
    class NoSend:
        def sendall(self,*args):pytest.fail('invalid report must not be sent')
    sender=ExecutionHealthSender(NoSend(),dict(schema_version=1,task_id='task',context_digest='context',source_session='source'))
    with pytest.raises(ValueError,match='actual navigation ledger'):
        sender.report('QUIESCING',ready=True)


def test_version_two_quiescing_report_crosses_inherited_channel():
    ch=channel(require_navigation=True)
    body=('idle=dict(schema_version=1,task_id="task",goal_count=0,goal=None,closed=False,error_count=0); '
          'sender.report("QUIESCING",ready=True,navigation=idle); time.sleep(2)')
    with running(ch,body):
        value=read(ch)
        assert value['phase']=='QUIESCING' and value['navigation']['goal_count']==0
