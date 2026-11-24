"""Explicit runtime ports for the original single TaskManager's lease guard.

Constructing this object starts no ROS node/device/process. The runtime owner
must supply its existing read-only node, verified context, independent sensor
store and final handoff collector. Attach the SAME Manager before admission.
No CLI/HTTP option silently enables it and no second Manager is constructed.
Fresh-map preparation still requires a separate zero-only mapping adapter.
"""
import copy
import secrets
import threading
import time
from framework.authority_protocol import AuthorityError,digest
from runtime.control_quiescence import ControlQuiescence
from runtime.control_velocity_source import RosTaskVelocitySource
from tasks.managed_task_control import ManagedTaskControl


class RuntimeManagedControl(ManagedTaskControl):
    def __init__(self,authority,*,node,observations,context_supplier,tap_attestation,
                 handoff_supplier,source_factory=RosTaskVelocitySource,clock=time.monotonic,
                 source_options=None):
        if not callable(source_factory) or not callable(handoff_supplier):
            raise ValueError('trusted runtime lifecycle ports required')
        self.runtime_lock=threading.RLock();self.manager=None
        self.node,self.observations=node,observations
        self.attestation=copy.deepcopy(tap_attestation)
        self.source_factory=source_factory;self.source_options=copy.deepcopy(source_options or {})
        if set(self.source_options)-{'raw_topic','guarded_topic','sample_prefix'}:
            raise ValueError('unsupported source option')
        self.source=None;self.source_binding=None;self.source_pending=False
        self.final_handoff=handoff_supplier
        quiescence=ControlQuiescence(observations,source_supplier=self._source,
            execution_supplier=self._execution,clock=clock)
        super().__init__(authority,inputs_supplier=observations.inputs,quiescence_supplier=quiescence,
            prepare_source=self._prepare_source,source_ready=lambda b:self._source(b) is not None and self._source(b).ready(b),
            source_endpoints=lambda b:self._require_source(b).source_endpoints(b),
            bind_source=lambda b,r:self._require_source(b).bind(b,r),
            launch_receipt_supplier=self._launch_receipt,cancel_executor=self._cancel,
            context_supplier=context_supplier,source_supplier=lambda:secrets.token_hex(16),
            output_supplier=observations.output,handoff_supplier=self._handoff,clock=clock)

    def attach_manager(self,manager):
        # Called once, before the server opens admission. Never adopt another
        # manager/recovered task or replace an active execution guard.
        with self.runtime_lock:
            if self.manager is not None:raise AuthorityError('CONTROL_MANAGER_ALREADY_ATTACHED')
            previous=getattr(manager,'current',None)
            terminal_ok=(previous is None or isinstance(previous,dict) and previous.get('state')=='finished'
                and isinstance(previous.get('result'),dict) and previous['result'].get('stopped_verified') is True)
            if (getattr(manager,'execution_guard',None) is not self or getattr(manager,'process',None) is not None
                    or not terminal_ok or getattr(manager,'recovery_error',None) is not None
                    or manager.motion_ownership.inspect().get('state')!='free'
                    or not callable(getattr(manager,'signal_task_cancel',None))):
                raise AuthorityError('CONTROL_MANAGER_ATTACHMENT_INVALID')
            self.manager=manager

    def prepare(self,task_id,payload,check):
        if self.manager is None:raise AuthorityError('CONTROL_MANAGER_NOT_ATTACHED')
        if payload.get('task') not in ('find_bottle','find_object','resume_search','return_home'):
            raise AuthorityError('CONTROL_MAPPING_PREPARATION_NOT_IMPLEMENTED')
        return super().prepare(task_id,payload,check)

    def _source(self,binding):
        with self.runtime_lock:
            return self.source if binding==self.source_binding else None

    def _require_source(self,binding):
        source=self._source(binding)
        if source is None:raise AuthorityError('CONTROL_TASK_SOURCE_UNKNOWN')
        return source

    def _execution(self,binding):
        with self.lock:
            if self.receipt is None or binding!=self._binding():
                raise AuthorityError('CONTROL_EXECUTION_OWNER_CHANGED')
            return copy.deepcopy(self.last_execution)

    def _prepare_source(self,binding,stop):
        with self.runtime_lock:
            if self.source_pending:raise AuthorityError('CONTROL_SOURCE_PREPARATION_BUSY')
            if self.source is not None:
                old=self.source.snapshot()
                if old.get('cleanup_complete') is not True or old.get('owned_group_gone') is not True:
                    raise AuthorityError('CONTROL_PREVIOUS_SOURCE_UNRESOLVED')
            self.source_pending=True;self.source_binding=copy.deepcopy(binding);self.source=None
        try:
            # Source construction/discovery may block. Cancellation does not
            # acquire runtime_lock and already owns this exact stop Event.
            source=self.source_factory(self.node,self.attestation,binding,stop_event=stop,**self.source_options)
            with self.runtime_lock:self.source=source
            source.wait_ready()
            if stop.is_set():raise AuthorityError('CONTROL_SOURCE_PREPARATION_CANCELLED')
        finally:
            with self.runtime_lock:self.source_pending=False

    def _launch_receipt(self,task_id):
        manager=self.manager
        if manager is None:return None
        # Manager holds its state lock through durable launch-permit events;
        # this cannot mistake the in-memory pre-fsync value for a receipt.
        with manager.lock:
            current,process=manager.current,manager.process
            if (not current or current.get('id')!=task_id or current.get('launch_state')!='permit_granted'
                    or process is None or process.poll() is not None):return None
            with self.lock:channel=self.health_channel
            if channel is None or channel.process is not process:return None
            return digest(dict(task_id=task_id,process_id=process.pid,
                service_instance=manager.service_instance,authority_generation=self.authority.generation))

    def _cancel(self,task_id):
        manager=self.manager
        if manager is None:raise AuthorityError('CONTROL_MANAGER_NOT_ATTACHED')
        return manager.signal_task_cancel(task_id)

    def _handoff(self,task_id,since):
        with self.runtime_lock:
            source=self.source;binding=copy.deepcopy(self.source_binding);pending=self.source_pending
        if source is None or pending or binding is None or binding['task_id']!=task_id:return None
        cleanup=source.snapshot()
        if cleanup.get('cleanup_complete') is not True or cleanup.get('owned_group_gone') is not True:return None
        # The external collector still has to prove real executor/Nav2 goal,
        # supervisor pause, fresh wheels, all other groups and legacy locks.
        evidence=self.final_handoff(task_id,since)
        if not isinstance(evidence,dict) or evidence.get('task_id')!=task_id:return None
        after=source.snapshot()
        if after.get('cleanup_complete') is not True or after.get('owned_group_gone') is not True:return None
        return copy.deepcopy(evidence)

    def snapshot(self):
        value=super().snapshot()
        with self.runtime_lock:
            source=self.source;pending=self.source_pending;attached=self.manager is not None
        value.update(runtime_manager_attached=attached,source_preparing=pending,
            owned_source=source.snapshot() if source is not None else None,
            independent_observations=self.observations.snapshot(),
            scope='explicit_existing_manager_runtime_ports')
        return value
