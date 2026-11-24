"""Task-only RoomMapper: inherit a bound health socket, never launch a stack.

The trusted parent must prepare the exact session and independently own/check
SLAM, Nav2, final output and localization context. This entry cannot prepare or
authorize them. It is deliberately absent from the legacy shell/HTTP routing.
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import time


def load_prepared_session(binding):
    from framework.mapping_execution import mapping_execution_artifact
    from .session_plan import load_session_plan
    binding=mapping_execution_artifact(binding)
    metadata,files=load_session_plan(Path(binding['session_directory']))
    if hashlib.sha256(files['session.json']).hexdigest()!=binding['session_sha256']:
        raise ValueError('Prepared mapping session changed after parent approval')
    if (metadata.get('fresh_map') is not True or metadata.get('autostart') is not False
            or metadata.get('starts_paused') is not True or metadata.get('real_output') is not True
            or metadata.get('resume_source') is not None or metadata.get('resume_stage')!='mapping'
            or metadata.get('original_start_pose') is not None):
        raise ValueError('Managed mapper requires a fresh, paused, real-output session')
    return metadata,files


def claim_execution(sender):
    """One attempt per immutable session; failed attempts are not erased/reused."""
    binding=sender.bootstrap['execution_artifact']
    load_prepared_session(binding)
    target=Path(binding['session_directory'])/'managed_execution.json'
    value=dict(schema_version=1,**{k:sender.bootstrap[k] for k in
        ('task_id','context_digest','source_session','execution_artifact')},
        pid=os.getpid(),started_monotonic_s=time.monotonic())
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as stream:
        json.dump(value,stream,sort_keys=True);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    fd=os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


class ManagedMappingLifecycle:
    """Only the real sender's one-shot ACTIVE acknowledgement permits enable.

    All callbacks execute on the mapper's single-threaded executor. No health
    thread can keep reporting while that executor is blocked or dead.
    """
    def __init__(self,mapper,sender,*,clock=time.monotonic):
        if (sender.bootstrap.get('schema_version')!=2
                or 'execution_artifact' not in sender.bootstrap
                or sender.bootstrap.get('task_id')!=mapper.task_id
                or getattr(mapper,'_managed_execution',False) is not True):
            raise ValueError('Bound mapping health schema 2 required')
        self.mapper,self.sender=mapper,sender
        self.activated=False;self.finalizing=False
        self.clock=clock;self.last_report=None;self.last_report_at=0.

    def report(self):
        if self.finalizing:
            value=dict(phase='FINALIZING',ready=False,navigation=self.mapper.navigator.control_observation())
        else:value=self.mapper.execution_observation(activated=self.activated)
        if value['phase']=='FINALIZING':
            self.finalizing=True;self.mapper._managed_activated=False
        now=self.clock()
        if value!=self.last_report or now-self.last_report_at>=.05:
            self.sender.report(value['phase'],ready=value['ready'],navigation=value['navigation'])
            self.last_report=value;self.last_report_at=now
        return value

    def activate(self,pump):
        if self.activated or self.finalizing:raise RuntimeError('Mapping activation is one-shot')
        def ready():
            value=self.report()
            if value['phase']!='READY_PAUSED' or value['ready'] is not True:
                raise RuntimeError('Mapping inputs changed before activation')
        ready()
        def waiting(seconds):
            pump(seconds);ready()
        self.sender.wait_active(pump=waiting)
        ready()  # ACK does not make a stale sensor/ledger or cancelled task ready.
        self.activated=True;self.mapper._managed_activated=True
        try:self.mapper.begin_start()
        except BaseException:
            self.finalize();raise
        self.report()

    def finalize(self):
        self.finalizing=True;self.mapper._managed_activated=False
        # Explicitly project terminal even if failure arose in readiness itself.
        self.sender.report('FINALIZING',ready=False,navigation=self.mapper.navigator.control_observation())


def cleanup_mapper(mapper,rclpy):
    """Attempt every owned cleanup even if one port fails; never infer stop."""
    errors=[]
    def attempt(call):
        try:call()
        except BaseException as exc:errors.append(exc)
    mapper._managed_activated=False
    if mapper.phase not in ('DONE','PARTIAL','FAULT','PAUSED'):
        attempt(lambda:mapper.stop('managed_executor_exit','FAULT'))
    if rclpy.ok():
        def pause():
            if mapper.enable.service_is_ready():mapper.request_enable(False)
        def cancel():
            from action_msgs.srv import CancelGoal
            if mapper.cancel.service_is_ready():mapper.cancel.call_async(CancelGoal.Request())
        attempt(pause);attempt(cancel)
        end=time.monotonic()+.5
        def drain():
            while rclpy.ok() and time.monotonic()<end:rclpy.spin_once(mapper,timeout_sec=.05)
        attempt(drain)
    for call in (lambda:mapper.pool.shutdown(wait=False,cancel_futures=True),
                 mapper.navigator.destroy,mapper.planner.destroy,mapper.log.close,mapper.destroy_node):
        attempt(call)
    return errors


def persist_task_result(folder,task_id,raw,*,error=None,cleanup_errors=(),cancelled=False):
    from framework.mapping_result import mapping_terminal
    value=mapping_terminal(raw,task_id=task_id,session_directory=folder,
        error=str(error) if error is not None else None,cancelled=cancelled,
        cleanup_errors=[dict(step='managed_mapper_cleanup',error=type(exc).__name__+': '+str(exc))
                        for exc in cleanup_errors])
    # Only the original parent can prove this process group gone. No fake
    # process_cleanup receipt is attached by the process about itself.
    target=Path(folder)/'result.json';temporary=target.with_suffix('.tmp')
    with temporary.open('x') as stream:
        json.dump(value,stream,ensure_ascii=False,allow_nan=False);stream.write('\n')
        stream.flush();os.fsync(stream.fileno())
    temporary.replace(target)
    return value


def main(args=None):
    # Refuse before ROS init, directories or device interfaces. There is no
    # --real/--autostart escape hatch and no ambient session-directory argument.
    if args not in (None,[]):raise ValueError('Managed mapper accepts no command arguments')
    if 'ROSDEMO_EXECUTOR_HEALTH_FD' not in os.environ:
        raise RuntimeError('Original Manager inherited health channel required')
    from .navigation_identity import load_execution_health_sender
    Sender=load_execution_health_sender()
    sender=Sender.from_fd(int(os.environ['ROSDEMO_EXECUTOR_HEALTH_FD']),
                          expected_task_id=os.environ.get('ROSDEMO_TASK_ID'))
    mapper=None;lifecycle=None;initialized=False;error=None;claimed=False;cleanup_errors=[]
    try:
        if sender.bootstrap['schema_version']!=2 or 'execution_artifact' not in sender.bootstrap:
            raise ValueError('Parent-bound prepared mapping artifact required')
        claim_execution(sender)
        claimed=True
        import rclpy
        from .node import RoomMapper
        rclpy.init(args=[]);initialized=True
        binding=sender.bootstrap['execution_artifact']
        mapper=RoomMapper(binding['session_directory'],execution_artifact=binding)
        lifecycle=ManagedMappingLifecycle(mapper,sender)
        deadline=time.monotonic()+30
        last_progress=[0.]
        def pump(seconds):
            rclpy.spin_once(mapper,timeout_sec=seconds)
            if time.monotonic()-last_progress[0]>=1:
                from framework.mapping_result import mapping_progress
                mapper.atomic_json(mapper.folder/'status.json',mapping_progress(
                    dict(state=mapper.phase,return_state=mapper.return_state),mapper.task_id))
                last_progress[0]=time.monotonic()
        while rclpy.ok():
            value=lifecycle.report()
            if value['phase']=='READY_PAUSED':break
            if value['phase']=='FINALIZING':raise RuntimeError('Mapping stopped before activation')
            if time.monotonic()>=deadline:raise TimeoutError('Prepared mapping inputs not ready')
            pump(.05)
        if not rclpy.ok():raise RuntimeError('ROS closed before mapping activation')
        lifecycle.activate(pump)
        while rclpy.ok():
            lifecycle.report()
            if mapper.phase in ('DONE','PARTIAL','FAULT','PAUSED'):break
            pump(.05)
        if mapper.phase not in ('DONE','PARTIAL','PAUSED'):
            raise RuntimeError('Managed mapping ended without a normal terminal state')
    except BaseException as exc:
        error=exc
    finally:
        # Final health precedes cancellation/cleanup. Losing this channel also
        # expires the independent parent lease; never synthesize stopped=True.
        if lifecycle is not None:
            try:lifecycle.finalize()
            except Exception:pass
        if mapper is not None:
            signal.signal(signal.SIGINT,signal.SIG_IGN)
            cleanup_errors=cleanup_mapper(mapper,rclpy)
            if cleanup_errors and error is None:error=cleanup_errors[0]
        try:
            if initialized:rclpy.try_shutdown()
        finally:sender.close()
        if claimed:
            persist_task_result(sender.bootstrap['execution_artifact']['session_directory'],
                sender.bootstrap['task_id'],getattr(mapper,'final_mapping_result',{}),
                error=error,cleanup_errors=cleanup_errors,cancelled=isinstance(error,KeyboardInterrupt))
    if error is not None:raise error
