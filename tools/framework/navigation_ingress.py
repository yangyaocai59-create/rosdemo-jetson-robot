"""Bound Nav2 source ingress retaining DDS source time through cached layers.

Trusted runtime constructs one instance AFTER exclusive producer handoff and
lease activation. Bare Twist cannot establish task ownership; source GIDs,
producer quiescence, and a new session are supplied by that runtime. This is
cooperative local software, not authentication of hostile DDS publishers.
"""
import copy
import threading
import time
from framework.authority_protocol import AuthorityError,identifier,integer,number
from framework.navigation_source import NavigationSourceSession


class NavigationIngress:
    def __init__(self,receipt,*,raw_endpoint,guarded_endpoint,submit,revoke,
                 producer_quiescent,activated,clock=time.monotonic,wall_clock=time.time,
                 max_age_s=.2,clock_step_s=.05,allow_startup_preroll=False):
        if type(allow_startup_preroll) is not bool:raise ValueError('explicit source preroll policy required')
        self.allow_startup_preroll=allow_startup_preroll
        if producer_quiescent is not True or activated is not True:
            raise AuthorityError('NAVIGATION_SOURCE_HANDOFF_REQUIRED')
        self.receipt=copy.deepcopy(receipt)
        identifier(self.receipt['task_id']);identifier(self.receipt['source_session'])
        self.clock,self.wall_clock=clock,wall_clock
        self.max_age=number(max_age_s,'source max age',minimum=.001,maximum=.25)
        self.clock_step=number(clock_step_s,'source clock step',minimum=.001,maximum=.1)
        self.submit,self.revoke=submit,revoke
        self.lock=threading.RLock()
        self.session=NavigationSourceSession(session_id=self.receipt['source_session'],
            raw_endpoint=raw_endpoint,guarded_endpoint=guarded_endpoint,clock=clock,source_max_age_s=self.max_age)
        self.started=number(clock(),'source start');self.wall_start=number(wall_clock(),'wall start')
        self.offset=self.wall_start-self.started
        self.last_stamp={'raw':-1,'guarded':-1}
        self.seq={'raw':-1,'guarded':-1}
        self.valid=True
        self.error=None

    def _generated(self,kind,stamp_ns):
        integer(stamp_ns,'DDS source stamp',minimum=1)
        now=number(self.clock(),'source receive monotonic')
        wall=number(self.wall_clock(),'source receive wall')
        stamp=stamp_ns/1e9
        if (abs((wall-now)-self.offset)>self.clock_step or stamp<self.wall_start
                or not 0<=wall-stamp<=self.max_age or stamp_ns<=self.last_stamp[kind]):
            raise AuthorityError('DDS_SOURCE_TIME_INVALID')
        self.last_stamp[kind]=stamp_ns
        return now-(wall-stamp)

    def raw(self,endpoint,source_stamp_ns):
        try:
            with self.lock:
                if not self.valid:raise AuthorityError('SOURCE_SESSION_INVALID')
                if self.allow_startup_preroll and self.seq['raw']<0:
                    integer(source_stamp_ns,'DDS source stamp',minimum=1)
                    if endpoint!=self.session.raw_endpoint:raise AuthorityError('RAW_SOURCE_INVALID')
                    if source_stamp_ns/1e9<self.wall_start:return None
                generated=self._generated('raw',source_stamp_ns)
                self.seq['raw']+=1
                self.session.raw_received(endpoint,self.seq['raw'],generated_monotonic_s=generated)
        except Exception as exc:
            self.retire(getattr(exc,'code','RAW_SOURCE_INVALID'))
            raise

    def guarded(self,endpoint,source_stamp_ns,*,linear,angular):
        try:
            with self.lock:
                if not self.valid:raise AuthorityError('SOURCE_SESSION_INVALID')
                if self.allow_startup_preroll and self.seq['raw']<0:
                    integer(source_stamp_ns,'DDS source stamp',minimum=1)
                    if endpoint!=self.session.guarded_endpoint:raise AuthorityError('GUARDED_SOURCE_INVALID')
                    if source_stamp_ns/1e9<self.wall_start:return None
                self._generated('guarded',source_stamp_ns)
                if self.seq['raw'] < 0:
                    # Subscription discovery/order is not a command. Keep zero
                    # until the new session's first fresh raw sample arrives.
                    return None
                self.seq['guarded']+=1
                command=self.session.guarded_received(endpoint,self.seq['guarded'],linear=linear,angular=angular)
            # Never wait for IPC under the source callback registration lock.
            # A concurrent retire revokes the Authority first; a late submission
            # remains bound to the retired lease and cannot gain a new fence.
            self.submit(copy.deepcopy(self.receipt),command)
            return command
        except Exception as exc:
            self.retire(getattr(exc,'code','GUARDED_SOURCE_INVALID'))
            raise

    def retire(self,reason='SOURCE_RETIRED'):
        with self.lock:
            if not self.valid:return
            self.valid=False;self.error=identifier(reason);self.session.retire()
        self.revoke(self.receipt['task_id'],reason=self.error)

    def snapshot(self):
        with self.lock:
            return dict(valid=self.valid,reason_code=self.error,source_session=self.receipt['source_session'],
                        task_id=self.receipt['task_id'],raw_sequence=self.seq['raw'],
                        guarded_sequence=self.seq['guarded'],motion_authorized=False)
