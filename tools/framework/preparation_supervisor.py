"""Bounded RESERVED initialization for an already verified localization context.

Fresh independent inputs can keep a zero-only reservation alive while the
existing executor initializes. They never activate it. A separate trusted
activation callback must establish source quiescence, active health, and the
child acknowledgement; no PID-only fallback or automatic retry exists.
"""
import threading
import time
from framework.authority_protocol import AuthorityError,exact,integer,number


def validate_input_snapshot(value,receipt,now,*,last_sequence=None):
    value=dict(exact(value,('schema_version','task_id','context_digest','source_session','input_seq','generated_monotonic_s','ready')))
    integer(value['input_seq'],'input sequence');number(value['generated_monotonic_s'],'input sample time')
    if (type(value['schema_version']) is not int or value['schema_version']!=1
            or any(value[k]!=receipt[k] for k in ('task_id','context_digest','source_session'))
            or value['ready'] is not True or not 0<=now-value['generated_monotonic_s']<=.2
            or last_sequence is not None and value['input_seq']<=last_sequence):
        raise AuthorityError('PREPARATION_INPUTS_INVALID')
    return value


class PreparationSupervisor:
    def __init__(self,authority,receipt,*,service_generation,sample_inputs,
                 execution_ready,manager_allows,activate,request_cancel,
                 clock=time.monotonic,timeout_s=30.,interval_s=.1):
        self.authority,self.receipt=authority,dict(receipt)
        self.service_generation=service_generation
        self.sample,self.execution_ready=sample_inputs,execution_ready
        self.manager_allows,self.activate,self.request_cancel=manager_allows,activate,request_cancel
        self.clock=clock
        self.interval=number(interval_s,'preparation interval',minimum=.01,maximum=.2)
        self.started=number(clock(),'preparation start')
        self.deadline=self.started+number(timeout_s,'initialization deadline',minimum=.1,maximum=60)
        self.last_now=self.started;self.input_sequence=-1;self.sequence=0
        self.closed=False;self.finished=False;self.error=None
        self.stop_event=threading.Event();self.close_lock=threading.Lock();self.tick_lock=threading.Lock()
        self.thread=None

    def tick(self):
        with self.tick_lock:
            if self.closed or self.finished:raise AuthorityError('PREPARATION_SUPERVISOR_CLOSED')
            try:
                now=number(self.clock(),'preparation tick')
                if not self.last_now<=now<self.deadline:raise AuthorityError('PREPARATION_DEADLINE_OR_CLOCK')
                self.last_now=now
                if self.manager_allows(self.receipt['task_id']) is not True:
                    raise AuthorityError('MANAGER_AUTHORIZATION_REVOKED')
                sampled=self.sample()
                observed=number(self.clock(),'preparation sample completion')
                if not now<=observed<self.deadline:raise AuthorityError('PREPARATION_DEADLINE_OR_CLOCK')
                self.last_now=observed
                value=validate_input_snapshot(sampled,self.receipt,observed,last_sequence=self.input_sequence)
                if self.closed:raise AuthorityError('PREPARATION_CANCELLED')
                if self.authority.snapshot()['state']!='RESERVED':raise AuthorityError('PREPARATION_LEASE_NOT_RESERVED')
                self.authority.health(self.receipt,self.sequence,ready=True,context_digest=self.receipt['context_digest'])
                self.receipt=self.authority.renew(self.receipt,self.sequence,service_generation=self.service_generation)
                self.input_sequence=value['input_seq'];self.sequence+=1
                ready=self.execution_ready(self.receipt['task_id'])
                # Discovery/health ports may block. Their return is not proof
                # that the bounded initialization window is still open.
                completed=number(self.clock(),'preparation readiness completion')
                if not observed<=completed<self.deadline:raise AuthorityError('PREPARATION_DEADLINE_OR_CLOCK')
                self.last_now=completed
                if ready is True:
                    if self.closed:raise AuthorityError('PREPARATION_CANCELLED')
                    if self.manager_allows(self.receipt['task_id']) is not True:
                        raise AuthorityError('MANAGER_AUTHORIZATION_REVOKED')
                    permitted=number(self.clock(),'preparation permission completion')
                    if not completed<=permitted<self.deadline:raise AuthorityError('PREPARATION_DEADLINE_OR_CLOCK')
                    self.last_now=permitted
                    self.activate(dict(self.receipt),self.sequence)
                    activated=number(self.clock(),'preparation activation completion')
                    if not permitted<=activated<self.deadline:raise AuthorityError('PREPARATION_DEADLINE_OR_CLOCK')
                    self.last_now=activated
                    final=self.authority.snapshot()
                    if (self.closed or final['state']!='ACTIVE' or final['fence']!=self.receipt['fence']
                            or final['context_digest']!=self.receipt['context_digest']):
                        raise AuthorityError('PREPARATION_ACTIVATION_UNCONFIRMED')
                    self.finished=True;self.stop_event.set()
                return self.snapshot()
            except Exception as exc:
                self.error=getattr(exc,'code','PREPARATION_SUPERVISOR_FAILED')
                self.close(reason=self.error);raise

    def start(self):
        if self.thread is not None or self.closed:raise AuthorityError('PREPARATION_ALREADY_STARTED')
        self.thread=threading.Thread(target=self._loop,daemon=True,name='zero-reservation-preparation')
        self.thread.start();return self

    def _loop(self):
        while not self.stop_event.wait(self.interval):
            try:self.tick()
            except Exception:return

    def close(self,*,reason='PREPARATION_CANCELLED'):
        with self.close_lock:
            if self.closed:return
            self.closed=True;self.stop_event.set()
        # Never wait for a blocked sampler/activation callback before revoke.
        try:self.authority.revoke(self.receipt['task_id'],reason=reason)
        except Exception:self.error=self.error or 'AUTHORITY_REVOKE_UNCONFIRMED'
        finally:
            try:self.request_cancel(self.receipt['task_id'])
            except Exception:self.error=self.error or 'EXECUTOR_CANCEL_UNCONFIRMED'

    def stop_renewing(self):
        """Local loop stop only; does not release ownership or prove a stop."""
        with self.close_lock:self.closed=True;self.stop_event.set()

    def snapshot(self):
        return dict(finished=self.finished,closed=self.closed,error_code=self.error,
            next_supervision_sequence=self.sequence,initialization_deadline=self.deadline,
            initialization_only=True,stopped_verified=None)
