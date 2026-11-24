"""Trusted lease supervision with explicit fresh execution facts, not PID liveness."""
import threading
import time
from framework.authority_protocol import AuthorityError, exact, integer, number


class LeaseSupervisor:
    def __init__(self, authority, receipt, *, service_generation, sample_health,
                 manager_allows, request_cancel, clock=time.monotonic, interval_s=.1,initial_sequence=1):
        self.authority, self.receipt = authority, dict(receipt)
        self.service_generation = service_generation
        self.sample = sample_health
        self.manager_allows = manager_allows
        self.request_cancel = request_cancel
        self.clock = clock
        self.interval = number(interval_s, 'supervisor interval', minimum=.01, maximum=.2)
        self.last_executor_seq = -1
        self.sequence = integer(initial_sequence,'initial supervision sequence',minimum=1)
        self.closed = False
        self.error = None
        self.stop_event = threading.Event()
        self.thread = None
        self.tick_lock = threading.Lock()
        self.close_lock = threading.Lock()
        self.last_observed_now=None

    def tick(self):
        with self.tick_lock:
            if self.closed: raise AuthorityError('LEASE_SUPERVISOR_CLOSED')
            try:
                now = number(self.clock(), 'supervisor time')
                if self.last_observed_now is not None and now<self.last_observed_now:
                    raise AuthorityError('SUPERVISOR_CLOCK_REGRESSED')
                if self.manager_allows(self.receipt['task_id']) is not True:
                    raise AuthorityError('MANAGER_AUTHORIZATION_REVOKED')
                value = self.sample()
                if self.closed:return
                observed=number(self.clock(),'supervisor sample completion')
                if observed<now:raise AuthorityError('SUPERVISOR_CLOCK_REGRESSED')
                now=observed;self.last_observed_now=observed
                exact(value, ('schema_version','task_id', 'context_digest', 'source_session', 'executor_seq',
                              'received_monotonic_s', 'ready'))
                integer(value['executor_seq'], 'executor sequence')
                number(value['received_monotonic_s'], 'health receive time')
                if (type(value['schema_version']) is not int or value['schema_version']!=1
                    or value['task_id'] != self.receipt['task_id'] or value['context_digest'] != self.receipt['context_digest']
                    or value['source_session'] != self.receipt['source_session'] or value['ready'] is not True
                    or value['executor_seq'] <= self.last_executor_seq
                    or not 0 <= now-value['received_monotonic_s'] <= .2):
                    raise AuthorityError('EXECUTION_HEALTH_INVALID')
                if self.closed: raise AuthorityError('LEASE_SUPERVISOR_CLOSED')
                self.authority.health(self.receipt, self.sequence, ready=True, context_digest=value['context_digest'])
                self.receipt = self.authority.renew(self.receipt, self.sequence, service_generation=self.service_generation)
                self.last_executor_seq = value['executor_seq']; self.sequence += 1
            except Exception as exc:
                if self.closed:return
                self.error = exc.code if isinstance(exc, AuthorityError) else 'SUPERVISOR_FAILED'
                self.close(reason=self.error)
                raise

    def start(self):
        if self.thread is not None or self.closed: raise AuthorityError('SUPERVISOR_ALREADY_STARTED')
        self.thread = threading.Thread(target=self._loop, daemon=True, name='motion-lease-supervision')
        self.thread.start()
        return self

    def _loop(self):
        while not self.stop_event.wait(self.interval):
            try: self.tick()
            except Exception: return

    def close(self, *, reason='MANAGER_CANCELLED',cancel_executor=True):
        if type(cancel_executor) is not bool:raise ValueError('explicit executor cancellation policy required')
        with self.close_lock:
            if self.closed: return
            self.closed = True
            self.stop_event.set()
        # Must not wait for a blocked health sampler/tick lock before revoke.
        revoked=False
        try:
            self.authority.revoke(self.receipt['task_id'], reason=reason);revoked=True
        except Exception: self.error = self.error or 'AUTHORITY_REVOKE_UNCONFIRMED'
        finally:
            if cancel_executor or not revoked:
                try: self.request_cancel(self.receipt['task_id'])
                except Exception: self.error = self.error or 'EXECUTOR_CANCEL_UNCONFIRMED'

    def begin_finalize(self):
        self.close(reason='EXECUTOR_FINALIZING',cancel_executor=False)
        return dict(renewal_stopped=self.closed,stopped_verified=None,error_code=self.error)

    def stop_renewing(self):
        with self.close_lock:self.closed=True;self.stop_event.set()
