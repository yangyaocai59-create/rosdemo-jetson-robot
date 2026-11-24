"""Inherited bounded executor-health channel, separate from lease authority.

Only the registered live process group may report. Kernel SCM_CREDENTIALS are
checked per packet; a report is not independent sensor readiness or permission
to activate/renew a lease. No socket path, secret argv, ROS or device IO.
"""
import copy
import os
import select
import socket
import struct
import time
from framework.authority_protocol import (AuthorityError,MAX_PACKET,decode,encode,exact,identifier,integer,number)
from framework.navigation_observation import NavigationObservationTracker,validate_navigation,execution_phase
from framework.mapping_execution import mapping_execution_artifact

PHASES=frozenset(('INITIALIZING','READY_PAUSED','ARMING','NAVIGATING','OBSERVING','CAPTURING','RETURNING','QUIESCING','FINALIZING'))


class ExecutionHealthChannel:
    def __init__(self,*,task_id,context_digest,source_session,clock=time.monotonic,max_age_s=.2,
                 require_navigation=False,execution_artifact=None):
        self.task_id=identifier(task_id);self.context_digest=identifier(context_digest)
        self.source_session=identifier(source_session);self.clock=clock
        self.max_age=number(max_age_s,'execution source age',minimum=.01,maximum=.3)
        if type(require_navigation) is not bool:raise ValueError('explicit navigation contract required')
        self.version=2 if require_navigation else 1
        if execution_artifact is not None and not require_navigation:
            raise ValueError('prepared mapping requires navigation health schema 2')
        self.execution_artifact=(mapping_execution_artifact(execution_artifact)
                                 if execution_artifact is not None else None)
        self.navigation=NavigationObservationTracker(self.task_id) if require_navigation else None
        self.parent,self.child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.parent.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        self.parent.setblocking(False)
        self.process=None;self.last_sequence=-1;self.latest=None;self.valid=True;self.error=None
        self.child_descriptor=self.child.fileno()
        self.activation_sent=False

    def bind(self,process):
        if self.process is not None or not self.valid:raise AuthorityError('EXECUTION_CHANNEL_ALREADY_BOUND')
        if (type(getattr(process,'pid',None)) is not int or process.pid<=1 or process.poll() is not None
                or os.getpgid(process.pid)!=process.pid):
            raise AuthorityError('EXECUTION_PROCESS_IDENTITY_UNVERIFIED')
        self.process=process
        packet=dict(schema_version=self.version,kind='executor_bootstrap',task_id=self.task_id,
                    context_digest=self.context_digest,source_session=self.source_session)
        if self.execution_artifact is not None:packet['execution_artifact']=dict(self.execution_artifact)
        try:self.parent.sendall(encode(packet))
        except OSError:
            self.invalidate('EXECUTION_BOOTSTRAP_UNCONFIRMED');raise
        # The child has its own inherited copy. Do not keep it open in Manager:
        # otherwise child death would not become EOF at the parent endpoint.
        self.child.close()

    def invalidate(self,reason):
        self.valid=False;self.error=identifier(reason);self.latest=None

    def poll(self):
        if not self.valid:raise AuthorityError(self.error or 'EXECUTION_CHANNEL_INVALID')
        if self.process is None:raise AuthorityError('EXECUTION_PROCESS_NOT_BOUND')
        if self.process.poll() is not None:
            self.invalidate('EXECUTION_PROCESS_EXITED');raise AuthorityError(self.error)
        for _ in range(8):
            try:raw,ancillary,flags,_=self.parent.recvmsg(MAX_PACKET,socket.CMSG_SPACE(12))
            except BlockingIOError:break
            except OSError:
                self.invalidate('EXECUTION_CHANNEL_LOST');raise AuthorityError(self.error) from None
            try:
                if not raw or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC):raise ValueError('invalid packet')
                creds=[struct.unpack('3i',data) for level,kind,data in ancillary
                       if level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS and len(data)==12]
                if len(creds)!=1:raise ValueError('kernel credentials missing')
                pid,uid,_=creds[0]
                if uid!=os.getuid() or os.getpgid(pid)!=self.process.pid or self.process.poll() is not None:
                    raise ValueError('unexpected executor process')
                value=decode(raw)
                keys=('schema_version','task_id','context_digest','source_session','executor_seq','phase','ready',
                      'generated_monotonic_s')
                exact(value,keys+(('navigation',) if self.version==2 else ()))
                if (type(value['schema_version']) is not int or value['schema_version']!=self.version
                        or value['task_id']!=self.task_id or value['context_digest']!=self.context_digest
                        or value['source_session']!=self.source_session or type(value['ready']) is not bool
                        or value['phase'] not in PHASES):raise ValueError('wrong execution context')
                if value['phase']=='QUIESCING' and self.version!=2:
                    raise ValueError('quiescing requires actual navigation ledger')
                integer(value['executor_seq'],'executor sequence')
                if value['executor_seq']<=self.last_sequence:raise ValueError('execution replay')
                received=number(self.clock(),'execution receive time')
                number(value['generated_monotonic_s'],'execution generation time')
                if not 0<=received-value['generated_monotonic_s']<=self.max_age:
                    raise ValueError('stale queued execution report')
                if self.navigation is not None:
                    value['navigation']=self.navigation.observe(value['navigation'])
                    if execution_phase(value['phase'],value['ready'],value['navigation'],self.task_id)!=value['phase']:
                        raise ValueError('phase conflicts with actual goal ledger')
                if not self.valid:raise AuthorityError('EXECUTION_CHANNEL_CLOSED')
                self.last_sequence=value['executor_seq']
                self.latest=dict(value,received_monotonic_s=received,source_pid=pid)
            except (AuthorityError,ValueError,TypeError,OSError,KeyError):
                self.invalidate('EXECUTION_REPORT_INVALID');raise AuthorityError(self.error) from None
        if not self.valid:raise AuthorityError(self.error or 'EXECUTION_CHANNEL_INVALID')
        return copy.deepcopy(self.latest) if self.latest is not None else None

    def close(self):
        self.invalidate('EXECUTION_CHANNEL_CLOSED')
        self.parent.close();self.child.close()

    def acknowledge_active(self,receipt,snapshot):
        """Trusted Manager calls only after final source binding and activation.

        No lease secret is given to the child. The final Guard still checks
        actual Authority state; this acknowledgement is not motion permission.
        """
        now=number(self.clock(),'activation acknowledgement time')
        if not self.valid or self.process is None or self.process.poll() is not None or self.activation_sent:
            raise AuthorityError('EXECUTION_ACTIVATION_UNAVAILABLE')
        if (receipt.get('task_id')!=self.task_id or receipt.get('context_digest')!=self.context_digest
                or receipt.get('source_session')!=self.source_session or snapshot.get('state')!='ACTIVE'
                or any(receipt.get(k)!=snapshot.get(k) for k in ('authority_generation','boot_id','fence','context_digest','source_session'))):
            raise AuthorityError('EXECUTION_ACTIVATION_IDENTITY_MISMATCH')
        number(snapshot.get('sampled_monotonic_s'),'authority sample')
        number(snapshot.get('deadline'),'activation deadline')
        if not 0<=now-snapshot['sampled_monotonic_s']<=.1 or not now<snapshot['deadline']<=now+2:
            raise AuthorityError('EXECUTION_ACTIVATION_STALE')
        packet=dict(schema_version=1,kind='executor_active_ack',task_id=self.task_id,
            context_digest=self.context_digest,source_session=self.source_session,
            authority_generation=snapshot['authority_generation'],boot_id=snapshot['boot_id'],
            fence=snapshot['fence'],deadline=snapshot['deadline'])
        self.parent.sendall(encode(packet));self.activation_sent=True


class ExecutionHealthSender:
    def __init__(self,channel,bootstrap):
        self.channel,self.bootstrap=channel,bootstrap;self.sequence=0
        self.activation_consumed=False

    @classmethod
    def from_fd(cls,fd,*,expected_task_id,timeout_s=2.):
        integer(fd,'health descriptor',minimum=3)
        number(timeout_s,'bootstrap timeout',minimum=.01,maximum=5)
        channel=socket.socket(fileno=fd)
        try:
            if channel.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)!=socket.SOCK_SEQPACKET:
                raise ValueError('inherited health socket required')
            _,uid,_=struct.unpack('3i',channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=os.getuid():raise ValueError('unexpected manager peer')
            if not select.select([channel],[],[],timeout_s)[0]:raise TimeoutError('executor bootstrap unavailable')
            raw,_,flags,_=channel.recvmsg(MAX_PACKET)
            if flags&socket.MSG_TRUNC:raise ValueError('bootstrap truncated')
            value=decode(raw)
            exact(value,('schema_version','kind','task_id','context_digest','source_session')+
                  (('execution_artifact',) if 'execution_artifact' in value else ()))
            if (type(value['schema_version']) is not int or value['schema_version'] not in (1,2)
                    or value['kind']!='executor_bootstrap' or value['task_id']!=expected_task_id):
                raise ValueError('bootstrap identity changed')
            for key in ('task_id','context_digest','source_session'):identifier(value[key])
            if 'execution_artifact' in value:
                if value['schema_version']!=2:raise ValueError('prepared mapping requires schema 2')
                value['execution_artifact']=mapping_execution_artifact(value['execution_artifact'])
            channel.setblocking(False)
            return cls(channel,value)
        except BaseException:channel.close();raise

    def report(self,phase,*,ready,navigation=None):
        if phase not in PHASES or type(ready) is not bool:raise ValueError('typed executor phase required')
        row={key:self.bootstrap[key] for key in ('task_id','context_digest','source_session')}
        version=self.bootstrap['schema_version']
        if phase=='QUIESCING' and version!=2:
            raise ValueError('quiescing requires actual navigation ledger')
        row.update(schema_version=version,executor_seq=self.sequence,phase=phase,ready=ready,
                   generated_monotonic_s=time.monotonic())
        if version==2:
            row['navigation']=validate_navigation(navigation,row['task_id'])
            row['phase']=execution_phase(phase,ready,row['navigation'],row['task_id'])
        elif navigation is not None:raise ValueError('navigation requires negotiated health schema 2')
        # Backpressure/lost parent is a failure, never an unbounded wait or an
        # invitation to keep an old motion lease alive independently.
        self.channel.sendall(encode(row));self.sequence+=1

    def close(self):self.channel.close()

    def wait_active(self,*,timeout_s=3.,pump=None):
        number(timeout_s,'activation wait',minimum=.01,maximum=5)
        if self.activation_consumed:raise AuthorityError('EXECUTION_ACTIVATION_ALREADY_CONSUMED')
        end=time.monotonic()+timeout_s
        while time.monotonic()<end:
            if select.select([self.channel],[],[],0)[0]:
                raw,_,flags,_=self.channel.recvmsg(MAX_PACKET)
                if not raw or flags&socket.MSG_TRUNC:raise AuthorityError('EXECUTION_ACTIVATION_UNCONFIRMED')
                value=decode(raw)
                exact(value,('schema_version','kind','task_id','context_digest','source_session',
                             'authority_generation','boot_id','fence','deadline'))
                if (type(value['schema_version']) is not int or value['schema_version']!=1
                        or value['kind']!='executor_active_ack'
                        or any(value[k]!=self.bootstrap[k] for k in ('task_id','context_digest','source_session'))):
                    raise AuthorityError('EXECUTION_ACTIVATION_IDENTITY_MISMATCH')
                identifier(value['authority_generation']);identifier(value['boot_id']);integer(value['fence'],'fence',minimum=1)
                number(value['deadline'],'activation deadline')
                if not time.monotonic()<value['deadline']<=time.monotonic()+2:
                    raise AuthorityError('EXECUTION_ACTIVATION_STALE')
                self.activation_consumed=True
                return value
            if pump is None:time.sleep(.01)
            else:pump(.02)
        raise AuthorityError('EXECUTION_ACTIVATION_TIMEOUT')
