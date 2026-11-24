"""ROS ports binding a task's read-only tap to its PhaseBoundSource.

No Nav2 client/goal, command publisher, activation or lease renewal. The
quiescence caller must ALSO prove the exact NavigationGoalLedger is idle and
collect fresh wheel feedback; zero observations alone do not prove a handoff.
"""
import threading
import time
from framework.authority_protocol import AuthorityError, identifier, integer, number
from runtime.navigation_tap import OwnedReadOnlyTap
from runtime.control_observations import endpoint


class RosTaskVelocitySource:
    def __init__(self, node, attestation, binding, *, stop_event,
                 raw_topic='/navigation/cmd_vel_raw',guarded_topic='/navigation/cmd_vel_scan_guarded',
                 sample_prefix='/navigation/lease_observations'):
        if not isinstance(binding,dict):raise ValueError('trusted Manager source binding required')
        if not isinstance(stop_event,threading.Event):raise ValueError('owned source stop Event required')
        self.stop=stop_event
        self.receipt=dict(binding)
        for key in ('task_id','context_digest','source_session'):identifier(self.receipt.get(key))
        self.node=node;self.raw_topic=node.resolve_topic_name(raw_topic);self.guarded_topic=node.resolve_topic_name(guarded_topic)
        self.lock=threading.RLock();self.port=None;self.router=None;self.endpoints=None
        self.last={};self.error=None;self.active=False
        self.born=time.time_ns()
        self.tap=OwnedReadOnlyTap(attestation,source_session=binding['source_session'],
            raw_topic=self.raw_topic,guarded_topic=self.guarded_topic,graph_ready=self._graph,
            attach=self._attach,detach=self._detach,sample_prefix=sample_prefix,
            sample_topic=sample_prefix+'/source_bus')
        self.tap.start(stop_event)

    def _graph(self,tap):
        # The sample publisher is this unique owned tap; producer endpoints are
        # separately fixed on first discovery and must not be silently rebound.
        infos=self.node.get_publishers_info_by_topic(tap.sample_topic)
        if (len(infos)!=1 or infos[0].node_name!='foundation_tap_'+tap.instance
                or infos[0].topic_type!='rosdemo_task_interfaces/msg/VelocitySourceSample'):return False
        endpoints={'tap':endpoint(bytes(infos[0].endpoint_gid).hex())}
        for kind,topic in (('raw',self.raw_topic),('guarded',self.guarded_topic)):
            infos=self.node.get_publishers_info_by_topic(topic)
            if len(infos)!=1 or infos[0].topic_type!='geometry_msgs/msg/Twist':return False
            endpoints[kind]=endpoint(bytes(infos[0].endpoint_gid).hex())
        with self.lock:
            if self.error:return False
            if self.endpoints is not None and endpoints!=self.endpoints:return False
            self.endpoints=endpoints
        return True

    def _attach(self,tap):
        from rosdemo_motion_guard.source_adapter import RosNavigationSource
        with self.lock:
            if self.port is not None:raise AuthorityError('VELOCITY_SOURCE_ALREADY_ATTACHED')
            self.port=RosNavigationSource(self.node,self,sample_topic=tap.sample_topic,tap_instance_id=tap.instance)

    def _detach(self,tap):
        with self.lock:port,self.port=self.port,None
        if port is not None:port.close()

    def wait_ready(self):return self.tap.wait_ready()

    def ready(self,binding):
        with self.lock:
            return binding==self.receipt and self.error is None and self.tap.ready()

    def source_endpoints(self,binding):
        if not self.ready(binding):raise AuthorityError('VELOCITY_SOURCE_NOT_READY')
        with self.lock:return dict(raw_endpoint=self.endpoints['raw'],guarded_endpoint=self.endpoints['guarded'])

    def bind(self,binding,router):
        if not self.ready(binding):raise AuthorityError('VELOCITY_SOURCE_NOT_READY')
        with self.lock:
            if self.router is not None:raise AuthorityError('VELOCITY_SOURCE_ALREADY_BOUND')
            if (router.receipt['source_session']!=self.receipt['source_session']
                    or any(router.receipt[k]!=self.receipt[k] for k in ('task_id','context_digest'))):
                raise AuthorityError('VELOCITY_SOURCE_BINDING_CHANGED')
            self.router=router;self.active=True

    def observe_velocity(self,kind,identity,stamp,*,linear,angular):
        with self.lock:
            if self.stop.is_set():return
            integer(stamp,'velocity native timestamp',minimum=1)
            if self.error or self.endpoints is None or identity!=self.endpoints[kind]:
                raise AuthorityError('VELOCITY_SOURCE_ENDPOINT_CHANGED')
            # Original, pre-final source time, never time of republishing.
            # Drop pre-construction queue contents before authorizing anything.
            if stamp<self.born:return
            if stamp>time.time_ns():raise AuthorityError('VELOCITY_SOURCE_FUTURE')
            previous=self.last.get(kind)
            if previous is not None and stamp<=previous['stamp_ns']:
                raise AuthorityError('VELOCITY_SOURCE_REPLAY')
            number(linear,'linear',minimum=-.15,maximum=.15)
            number(angular,'angular',minimum=-.4,maximum=.4)
            self.last[kind]=dict(stamp_ns=stamp,linear=linear,angular=angular)

    def raw(self,identity,stamp):
        self._forward('raw',identity,stamp)

    def guarded(self,identity,stamp,*,linear,angular):
        self._forward('guarded',identity,stamp,linear=linear,angular=angular)

    def _forward(self,kind,identity,stamp,**velocity):
        with self.lock:
            router=self.router if self.active and not self.stop.is_set() else None
        if router is None or stamp<self.born:return
        try:getattr(router,kind)(identity,stamp,**velocity)
        except AuthorityError as exc:
            # An already-running callback can lose its lease while submitting.
            # The Authority still rejects it. Only an expected retirement after
            # this exact source's stop request is normal cancellation, not a
            # new malformed-observation fault. Other errors remain visible.
            if not (self.stop.is_set() and exc.code in (
                    'LEASE_NOT_ACTIVE','SOURCE_SESSION_INVALID')):raise

    def producer_zero(self,binding):
        """Last native samples are zero, with no later sample or graph change.

        This is an observation fact only. It has no standalone freshness/idle
        authority and must be combined with the actual goal ledger + wheels.
        """
        if not self.ready(binding):return False
        with self.lock:
            return set(self.last)=={'raw','guarded'} and all(
                value['linear']==0. and value['angular']==0. for value in self.last.values())

    def retire(self,reason='VELOCITY_SOURCE_RETIRED'):
        with self.lock:
            self.error=self.error or identifier(reason);self.active=False;router=self.router
        if router is not None:router.retire(self.error)
        if self.tap.stop is not None:self.tap.stop.set()

    def snapshot(self):
        with self.lock:
            return dict(self.tap.snapshot(),source_bound=self.router is not None,reason_code=self.error or self.tap.reason,
                native_samples_observed=sorted(self.last),stopped_verified=None)
