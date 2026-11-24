"""Task-owned source phases; fresh executor progress may command ZERO only.

No second Manager, no activation or renewal. Nonzero still requires the new
phase's fresh Nav2 raw source. Trusted runtime supplies independent input and
quiescence evidence; a child report alone cannot authorize navigation.
"""
import copy
import threading
import time
from framework.authority_protocol import AuthorityError,identifier,integer,number
from framework.navigation_ingress import NavigationIngress


class PhaseBoundSource:
    HOLD_PHASES=frozenset(('READY_PAUSED','ARMING','OBSERVING','CAPTURING'))
    NAV_PHASES=frozenset(('NAVIGATING','RETURNING'))

    def __init__(self,authority,receipt,*,raw_endpoint,guarded_endpoint,
                 clock=time.monotonic,wall_clock=time.time):
        snapshot=authority.snapshot()
        if (snapshot['state']!='ACTIVE' or snapshot['context_digest']!=receipt['context_digest']
                or snapshot['source_session']!=receipt['source_session']):
            raise AuthorityError('PHASE_SOURCE_REQUIRES_ACTIVE_OWNER')
        self.authority,self.receipt=authority,copy.deepcopy(receipt)
        self.raw_endpoint=identifier(raw_endpoint);self.guarded_endpoint=identifier(guarded_endpoint)
        self.clock,self.wall_clock=clock,wall_clock
        self.lock=threading.RLock();self.mode='HOLD';self.valid=True;self.error=None
        self.entered=number(clock(),'phase start');self.offset=number(wall_clock(),'phase wall')-self.entered
        self.health=None;self.health_seq=-1;self.command_seq=0;self.quiescence_at=None
        self.source=None

    def _now(self):
        now=number(self.clock(),'phase time');wall=number(self.wall_clock(),'phase wall')
        if now<self.entered or abs(wall-now-self.offset)>.05:
            raise AuthorityError('PHASE_SOURCE_CLOCK_CHANGED')
        if not self.valid:raise AuthorityError('PHASE_SOURCE_INVALID')
        return now,wall

    def _send(self,linear,angular,generated):
        # Runtime uses the same local pure Authority. Keep phase change and
        # local submit serialized; no IO callback is accepted here.
        self.authority.submit(self.receipt,self.command_seq,source_session=self.receipt['source_session'],
            generated_monotonic_s=generated,linear=linear,angular=angular)
        self.command_seq+=1

    def _zero(self,now):
        if self.health is None or not 0<=now-self.health['generated_monotonic_s']<=.2:
            raise AuthorityError('PHASE_EXECUTION_HEALTH_STALE')
        self._send(0.,0.,self.health['generated_monotonic_s'])

    def observe_execution(self,sample,*,inputs_ready,quiescence=None):
        try:
            with self.lock:
                now,_=self._now()
                if (not isinstance(sample,dict) or inputs_ready is not True or sample.get('ready') is not True
                        or any(sample.get(k)!=self.receipt[k] for k in ('task_id','context_digest','source_session'))):
                    raise AuthorityError('PHASE_EXECUTION_CONTEXT_INVALID')
                integer(sample.get('executor_seq'),'execution sequence')
                number(sample.get('generated_monotonic_s'),'execution generation')
                if sample['executor_seq']<=self.health_seq or not 0<=now-sample['generated_monotonic_s']<=.2:
                    raise AuthorityError('PHASE_EXECUTION_HEALTH_STALE')
                self.health=copy.deepcopy(sample);self.health_seq=sample['executor_seq']
                phase=sample.get('phase')
                if phase=='QUIESCING':
                    # Cancellation is not terminal evidence. Drop the old
                    # nonzero source immediately while its ledger resolves.
                    # This phase cannot establish proof for another goal.
                    if quiescence is not None:
                        raise AuthorityError('PHASE_QUIESCING_CANNOT_PROVE_IDLE')
                    if self.mode!='QUIESCING':self.entered=now
                    self.mode='QUIESCING';self.source=None;self.quiescence_at=None
                    self._zero(now)
                elif phase in self.HOLD_PHASES:
                    if self.mode!='HOLD':
                        self.mode='HOLD';self.entered=now;self.quiescence_at=None
                        self.source=None
                    self._zero(now)
                    if quiescence is not None:
                        if (any(quiescence.get(k)!=self.receipt[k] for k in ('task_id','context_digest','source_session'))
                                or any(quiescence.get(k) is not True for k in ('goal_ledger_idle','producer_zero','wheels_stopped'))):
                            raise AuthorityError('PHASE_QUIESCENCE_INVALID')
                        stamp=number(quiescence.get('received_monotonic_s'),'quiescence time')
                        if not self.entered<=stamp<=now or now-stamp>.3:
                            raise AuthorityError('PHASE_QUIESCENCE_STALE')
                        self.quiescence_at=stamp
                elif phase in self.NAV_PHASES:
                    if self.mode!='NAVIGATION':
                        if self.quiescence_at is None or not 0<=now-self.quiescence_at<=.3:
                            raise AuthorityError('PHASE_NAVIGATION_HANDOFF_REQUIRED')
                        self.mode='NAVIGATION';self.entered=now
                        source=None
                        def submit(receipt,command):
                            with self.lock:
                                # A late callback from an old local phase may
                                # not submit against the next phase's owner.
                                if self.valid and self.mode=='NAVIGATION' and self.source is source:
                                    self._send(command['linear'],command['angular'],command['generated_monotonic_s'])
                        def revoke(task_id,*,reason):
                            with self.lock:
                                if self.source is source and self.mode=='NAVIGATION':
                                    return self.retire_task(task_id,reason=reason)
                        source=NavigationIngress(self.receipt,raw_endpoint=self.raw_endpoint,
                            guarded_endpoint=self.guarded_endpoint,submit=submit,revoke=revoke,
                            producer_quiescent=True,activated=True,clock=self.clock,wall_clock=self.wall_clock,
                            max_age_s=min(.2,self.authority.command_age),allow_startup_preroll=True)
                        self.source=source
                    # No new raw command yet: this is an explicit fresh zero
                    # from execution progress, not a refreshed cached Twist.
                    if self.source.seq['raw']<0:self._zero(now)
                else:raise AuthorityError('PHASE_EXECUTION_NOT_ACTIVE')
        except Exception as exc:
            self.retire(getattr(exc,'code','PHASE_SOURCE_FAILED'));raise

    def _metadata(self,endpoint,expected,stamp):
        now,wall=self._now();integer(stamp,'DDS source stamp',minimum=1)
        if endpoint!=expected:raise AuthorityError('PHASE_PUBLISHER_CHANGED')
        if stamp/1e9>wall:raise AuthorityError('PHASE_SOURCE_FUTURE')
        return now,wall

    def raw(self,endpoint,source_stamp_ns):
        try:
            with self.lock:
                self._metadata(endpoint,self.raw_endpoint,source_stamp_ns)
                if self.mode=='NAVIGATION':self.source.raw(endpoint,source_stamp_ns)
        except Exception as exc:self.retire(getattr(exc,'code','PHASE_RAW_INVALID'));raise

    def guarded(self,endpoint,source_stamp_ns,*,linear,angular):
        try:
            with self.lock:
                now,_=self._metadata(endpoint,self.guarded_endpoint,source_stamp_ns)
                number(linear,'linear',minimum=-.15,maximum=.15);number(angular,'angular',minimum=-.4,maximum=.4)
                if self.mode in ('HOLD','QUIESCING') or (linear==0. and angular==0.):
                    self._zero(now);return None
                return self.source.guarded(endpoint,source_stamp_ns,linear=linear,angular=angular)
        except Exception as exc:self.retire(getattr(exc,'code','PHASE_GUARDED_INVALID'));raise

    def retire_task(self,task_id,*,reason):
        if task_id!=self.receipt['task_id']:raise AuthorityError('PHASE_TASK_IDENTITY_MISMATCH')
        return self.retire(reason)

    def retire(self,reason='PHASE_SOURCE_RETIRED'):
        with self.lock:
            if not self.valid:return
            self.valid=False;self.error=identifier(reason)
        return self.authority.revoke(self.receipt['task_id'],reason=self.error)

    def snapshot(self):
        with self.lock:return dict(valid=self.valid,mode=self.mode,reason_code=self.error,
            source_session=self.receipt['source_session'],task_id=self.receipt['task_id'],
            health_sequence=self.health_seq,command_sequence=self.command_seq,motion_authorized=False)
