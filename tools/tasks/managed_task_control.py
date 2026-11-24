"""Compose the existing Manager guard, preparation, health and source phases.

Ports are trusted runtime adapters, not HTTP inputs. No Manager is created and
no ROS/device is initialized here. Source preparation receives a stop Event;
cancellation only sets it and never waits for source process cleanup. The
existing independent handoff supplier must verify all owned source resources.
"""
import threading
import time
import copy
from tasks.authority_guard import ManagerAuthorityGuard
from framework.authority_protocol import AuthorityError,context,identifier
from framework.execution_health import ExecutionHealthChannel
from framework.preparation_supervisor import PreparationSupervisor,validate_input_snapshot
from framework.lease_supervisor import LeaseSupervisor
from framework.phase_bound_source import PhaseBoundSource
from framework.navigation_observation import navigation_idle,validate_navigation


class ManagedTaskControl(ManagerAuthorityGuard):
    def __init__(self,authority,*,inputs_supplier,quiescence_supplier,prepare_source,
                 source_ready,source_endpoints,bind_source,launch_receipt_supplier,
                 cancel_executor,initialization_timeout_s=30.,clock=time.monotonic,
                 execution_launch_supplier=None,**guard_ports):
        if not all(callable(p) for p in (inputs_supplier,quiescence_supplier,prepare_source,
                source_ready,source_endpoints,bind_source,launch_receipt_supplier,cancel_executor)):
            raise ValueError('trusted callable control ports required')
        self.inputs_supplier=inputs_supplier;self.quiescence_supplier=quiescence_supplier
        self.prepare_source=prepare_source;self.source_ready=source_ready
        self.source_endpoints=source_endpoints;self.bind_source=bind_source
        self.launch_receipt_supplier=launch_receipt_supplier;self.cancel_executor=cancel_executor
        self.initialization_timeout=initialization_timeout_s
        self.allowed=False;self.initializer=None;self.supervisor=None;self.phase_source=None
        self.last_execution=None;self.source_stop=threading.Event()
        if execution_launch_supplier is not None and not callable(execution_launch_supplier):
            raise ValueError('trusted prepared execution supplier required')
        self.execution_launch_supplier=execution_launch_supplier;self.prepared_launch=None
        super().__init__(authority,clock=clock,health_channel_factory=self._health_channel,**guard_ports)

    def _health_channel(self,receipt):
        # Deployment supplies this from its ORIGINAL prepared Runtime owner,
        # not task JSON/HTTP, and must recheck installed code and configuration.
        value=self.execution_launch_supplier(copy.deepcopy(receipt)) if self.execution_launch_supplier else None
        artifact=None
        if value is not None:
            from framework.mapping_execution import mapping_execution_artifact
            from framework.bound_spawn_gate_candidate import _fixed_argv
            if not isinstance(value,dict) or set(value)!={'executable','execution_artifact'}:
                raise ValueError('fixed prepared mapping execution required')
            _fixed_argv(value['executable'],'mapping-task')
            artifact=mapping_execution_artifact(value['execution_artifact'])
            value=dict(executable=value['executable'],execution_artifact=artifact)
        with self.lock:
            if self.receipt!=receipt or self.prepare_cancelled:
                raise AuthorityError('CONTROL_EXECUTION_OWNER_CHANGED')
            self.prepared_launch=copy.deepcopy(value)
        return ExecutionHealthChannel(task_id=receipt['task_id'],context_digest=receipt['context_digest'],
            source_session=receipt['source_session'],clock=self.clock,require_navigation=True,
            execution_artifact=artifact)

    def executor_launch(self,task_id):
        with self.lock:
            if self.task_id!=task_id or self.receipt is None or self.prepare_cancelled:
                raise AuthorityError('CONTROL_EXECUTION_OWNER_CHANGED')
            if self.prepared_launch is None:return None
            if self.health_channel is None or not self.health_channel.valid:
                raise AuthorityError('EXECUTION_CHANNEL_INVALID')
            if self.health_channel.execution_artifact!=self.prepared_launch['execution_artifact']:
                raise AuthorityError('CONTROL_EXECUTION_ARTIFACT_CHANGED')
            return copy.deepcopy(self.prepared_launch)

    def _binding(self):
        with self.lock:
            if self.receipt is None:raise AuthorityError('CONTROL_OWNER_UNAVAILABLE')
            return dict(schema_version=1,**{key:self.receipt[key] for key in (
                'task_id','context_digest','source_session','authority_generation','boot_id','fence')})

    def _require_binding(self,binding):
        # An IO callback may outlive cancellation and the old handoff. Never
        # resolve its owner through whichever task happens to be current now.
        with self.lock:
            if binding!=self._binding():raise AuthorityError('CONTROL_CALLBACK_OWNER_CHANGED')

    def _allows(self,task_id):
        with self.lock:return self.allowed and self.task_id==task_id and self.receipt is not None

    def _inputs(self,binding=None):
        binding=self._binding() if binding is None else binding
        self._require_binding(binding)
        with self.lock:expected=dict(self.expected_context)
        if context(self.context_supplier())!=expected:
            raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
        value=self.inputs_supplier(binding)
        self._require_binding(binding)
        return value

    def prepare(self,task_id,payload,check):
        super().prepare(task_id,payload,check)
        with self.lock:
            if (self.prepare_cancelled or self.receipt is None or self.task_id!=task_id
                    or self.authority.snapshot()['state']!='RESERVED'):
                raise AuthorityError('AUTHORITY_PREPARATION_CANCELLED')
            self.allowed=True;self.source_stop=threading.Event()
            self.initializer=self.supervisor=self.phase_source=None;self.last_execution=None
            receipt=dict(self.receipt)
            binding=self._binding()
            self.initializer=PreparationSupervisor(self.authority,receipt,
                service_generation=self.expected_context['service_generation'],sample_inputs=lambda:self._inputs(binding),
                execution_ready=self._ready,manager_allows=self._allows,activate=self._activate,
                request_cancel=self.cancel_executor,clock=self.clock,timeout_s=self.initialization_timeout)
        self.initializer.start()
        try:
            self.prepare_source(self._binding(),self.source_stop)
            if not self._allows(task_id):raise AuthorityError('AUTHORITY_PREPARATION_CANCELLED')
            return self.snapshot()
        except BaseException:
            self.revoke(task_id);raise

    def _ready(self,task_id):
        if not self._allows(task_id):return False
        with self.lock:channel=self.health_channel;binding=self._binding()
        if channel is None or channel.process is None:return False
        value=channel.poll()
        if value is None:return False
        with self.lock:
            self._require_binding(binding)
            self.last_execution=value
        return (value['ready'] is True and value['phase']=='READY_PAUSED'
                and navigation_idle(value['navigation'],task_id)
                and 0<=self.clock()-value['generated_monotonic_s']<=.2
                and self.source_ready(self._binding()) is True
                and self.launch_receipt_supplier(task_id) is not None)

    def _activate(self,receipt,next_sequence):
        if not self._allows(receipt['task_id']):raise AuthorityError('CONTROL_PREPARATION_CANCELLED')
        binding=dict(schema_version=1,**{key:receipt[key] for key in (
            'task_id','context_digest','source_session','authority_generation','boot_id','fence')})
        self._require_binding(binding)
        self._output()
        validate_input_snapshot(self._inputs(binding),receipt,self.clock())
        launch=identifier(self.launch_receipt_supplier(receipt['task_id']),'launch receipt')
        if self.last_execution is None or not navigation_idle(self.last_execution['navigation'],binding['task_id']):
            raise AuthorityError('CONTROL_NAVIGATION_NOT_QUIESCENT')
        proof=self.quiescence_supplier(binding,0.)
        if (not isinstance(proof,dict)
                or any(proof.get(k)!=binding[k] for k in ('task_id','context_digest','source_session'))
                or any(proof.get(k) is not True for k in ('goal_ledger_idle','producer_zero','wheels_stopped'))
                or type(proof.get('received_monotonic_s')) not in (int,float)
                or not 0<=self.clock()-proof['received_monotonic_s']<=.2):
            raise AuthorityError('CONTROL_INITIAL_HANDOFF_REQUIRED')
        endpoints=self.source_endpoints(binding)
        if not isinstance(endpoints,dict) or set(endpoints)!={'raw_endpoint','guarded_endpoint'}:
            raise AuthorityError('CONTROL_SOURCE_ENDPOINTS_UNVERIFIED')
        # Supplier IO/discovery may consume the earlier observation window.
        # Recheck the actual input/output binding immediately before activation,
        # rather than treating an old preparation result as a fresh grant.
        if self.source_ready(binding) is not True:raise AuthorityError('CONTROL_SOURCE_UNAVAILABLE')
        self._output()
        validate_input_snapshot(self._inputs(binding),receipt,self.clock())
        if not 0<=self.clock()-proof['received_monotonic_s']<=.2:
            raise AuthorityError('CONTROL_INITIAL_HANDOFF_STALE')
        self.authority.activate(receipt,launch_receipt=launch,producer_quiescent=True)
        router=PhaseBoundSource(self.authority,receipt,clock=self.clock,**endpoints)
        router.observe_execution(self.last_execution,inputs_ready=True)
        with self.lock:
            self._require_binding(binding)
            if not self.allowed:raise AuthorityError('CONTROL_PREPARATION_CANCELLED')
            self.phase_source=router
        self.bind_source(binding,router)
        supervisor=LeaseSupervisor(self.authority,receipt,
            service_generation=self.expected_context['service_generation'],sample_health=lambda:self._sample_active(binding),
            manager_allows=self._allows,request_cancel=self.cancel_executor,clock=self.clock,
            initial_sequence=next_sequence)
        with self.lock:
            self._require_binding(binding)
            if not self.allowed:raise AuthorityError('CONTROL_PREPARATION_CANCELLED')
            self.supervisor=supervisor
        supervisor.start()
        self.acknowledge_activation(receipt['task_id'])

    def _sample_active(self,binding=None):
        binding=self._binding() if binding is None else binding
        self._require_binding(binding)
        value=self.poll_execution_health(binding['task_id'])
        if value is None:raise AuthorityError('EXECUTION_REPORT_UNAVAILABLE')
        with self.lock:
            self._require_binding(binding)
            self.last_execution=value
            supervisor,router,stop=self.supervisor,self.phase_source,self.source_stop
            receipt=dict(self.receipt)
        if value['phase']=='FINALIZING':
            if supervisor is not None:supervisor.begin_finalize()
            if router is not None:router.retire('EXECUTOR_FINALIZING')
            stop.set()
            with self.lock:
                self._require_binding(binding)
                self.allowed=False
            return None
        navigation=validate_navigation(value.get('navigation'),binding['task_id'])
        if navigation['closed'] or navigation['error_count']:
            raise AuthorityError('CONTROL_NAVIGATION_LEDGER_UNAVAILABLE')
        if value['phase'] in PhaseBoundSource.HOLD_PHASES and not navigation_idle(navigation,binding['task_id']):
            raise AuthorityError('CONTROL_HOLD_WITH_UNRESOLVED_GOAL')
        validate_input_snapshot(self._inputs(binding),receipt,self.clock())
        if self.source_ready(binding) is not True:raise AuthorityError('CONTROL_SOURCE_UNAVAILABLE')
        if router is None:raise AuthorityError('CONTROL_SOURCE_UNBOUND')
        # First enter HOLD and establish its time boundary, then gather fresh
        # idle/producer/wheel proof on a later sample. Evidence collected before
        # the transition cannot prove that the new hold interval stayed quiet.
        proof=(self.quiescence_supplier(binding,router.entered)
               if value['phase'] in PhaseBoundSource.HOLD_PHASES and router.snapshot()['mode']=='HOLD' else None)
        self._require_binding(binding)
        router.observe_execution(value,inputs_ready=True,quiescence=proof)
        return dict(schema_version=1,task_id=binding['task_id'],context_digest=binding['context_digest'],
            source_session=binding['source_session'],executor_seq=value['executor_seq'],
            received_monotonic_s=value['generated_monotonic_s'],ready=True)

    def revoke(self,task_id):
        with self.lock:
            matches=self.task_id==task_id or self.preparing is not None and self.preparing[0]==task_id
            if matches:self.allowed=False
            initializer=self.initializer if matches else None
            supervisor=self.supervisor if matches else None
            stop=self.source_stop if matches else None
        # Stop accepting source callbacks before the potentially slow revoke
        # IPC. This does not replace the Authority's independent revocation.
        if stop is not None:stop.set()
        try:return super().revoke(task_id)
        finally:
            if matches:
                stop.set()
                if initializer is not None:initializer.stop_renewing()
                if supervisor is not None:supervisor.stop_renewing()

    def finish(self,task_id,*args,**kwargs):
        with self.lock:matches=self.task_id==task_id and self.receipt is not None
        if matches:
            self.authority.revoke(task_id,reason='EXECUTOR_FINISHED')
            self.revoke(task_id)
        return super().finish(task_id,*args,**kwargs)

    def snapshot(self):
        value=super().snapshot()
        value.update(initialization=self.initializer.snapshot() if self.initializer else None,
                     execution_phase=(self.last_execution or {}).get('phase'),
                     source=self.phase_source.snapshot() if self.phase_source else None,
                     source_stop_requested=self.source_stop.is_set())
        return value
