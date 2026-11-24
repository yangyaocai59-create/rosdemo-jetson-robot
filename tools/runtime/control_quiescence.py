"""Compose live navigation, source and independent wheel evidence; no grant.

Trusted runtime ports only. A phase string, cancel acknowledgement, old cached
zero or a process PID cannot stand in for an actual idle goal ledger. This
checks an active-phase handoff, not final process/lock cleanup after exit.
"""
import time
from framework.authority_protocol import AuthorityError, identifier, number
from framework.navigation_observation import navigation_idle


class ControlQuiescence:
    def __init__(self, observations, *, source_supplier, execution_supplier, clock=time.monotonic):
        if not callable(source_supplier) or not callable(execution_supplier):
            raise ValueError('trusted source and executor suppliers required')
        self.observations=observations
        self.source_supplier,self.execution_supplier=source_supplier,execution_supplier
        self.clock=clock

    def __call__(self,binding,since):
        now=number(self.clock(),'quiescence check');number(since,'phase start')
        if since>now:raise AuthorityError('CONTROL_QUIESCENCE_CLOCK_INVALID')
        if not isinstance(binding,dict):raise ValueError('task binding required')
        for key in ('task_id','context_digest','source_session'):identifier(binding.get(key))
        # Uses actual sensor ages and graph binding; no cached readiness bit.
        self.observations.inputs(binding)
        execution=self.execution_supplier(binding)
        if execution is None:return None
        if (type(execution.get('schema_version')) is not int or execution['schema_version']!=2
                or any(execution.get(k)!=binding[k] for k in ('task_id','context_digest','source_session'))):
            raise AuthorityError('CONTROL_QUIESCENCE_EXECUTOR_MISMATCH')
        generated=number(execution.get('generated_monotonic_s'),'executor source time')
        if not 0<=now-generated<=.2:return None
        if execution.get('ready') is not True or execution.get('phase') not in ('READY_PAUSED','ARMING','OBSERVING','CAPTURING'):
            return None
        if not navigation_idle(execution.get('navigation'),binding['task_id']):return None
        source=self.source_supplier(binding)
        if source is None or source.ready(binding) is not True:return None
        if source.producer_zero(binding) is not True:return None
        wheels=self.observations.wheel_stop(since)
        if wheels['stopped_verified'] is not True:return None
        # Potentially slow trusted ports may have consumed the freshness window.
        # No source timestamp is refreshed by taking this composite snapshot.
        checked=number(self.clock(),'quiescence completion')
        if checked<now or checked-generated>.2:return None
        self.observations.inputs(binding)
        if source.ready(binding) is not True or source.producer_zero(binding) is not True:return None
        if self.observations.wheel_stop(since)['stopped_verified'] is not True:return None
        checked=number(self.clock(),'quiescence final observation')
        if checked<now or checked-generated>.2:return None
        self.observations.inputs(binding)
        return dict(task_id=binding['task_id'],context_digest=binding['context_digest'],
            source_session=binding['source_session'],received_monotonic_s=checked,
            goal_ledger_idle=True,producer_zero=True,wheels_stopped=True)
