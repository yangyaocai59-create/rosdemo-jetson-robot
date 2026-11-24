"""Consume provenance from a trusted C++ rclcpp MessageInfo tap.

Humble rclpy's executor discards MessageInfo; two-argument callbacks are not
supported on this installation. This validates the tap/session plus original
DDS metadata. It is not authentication of deliberately forged DDS envelopes.
"""
import threading

_BUS_LOCK=threading.Lock()


class _SourceBus:
    """One read-only subscription owned by the runtime node, not a task.

    Task cleanup only unregisters its ingress. Destroying a ROS subscription
    from the tap's reaper races Humble's executor take phase. The runtime owner
    destroys this bounded shared entity with the node AFTER executor shutdown.
    """
    def __init__(self,node,topic,message_type,qos):
        self.lock=threading.Lock();self.port=None
        self.subscription=node.create_subscription(message_type,topic,self.receive,qos)

    def claim(self,port):
        with self.lock:
            if self.port is not None:raise ValueError('velocity source bus already bound')
            self.port=port

    def release(self,port):
        with self.lock:
            if self.port is port:self.port=None

    def receive(self,sample):
        with self.lock:port=self.port
        # Queued envelopes from a retired tap cannot reach the next ingress.
        # Dropping another session never refreshes source time/readiness.
        if (port is not None and getattr(sample,'tap_instance_id',None)==port.instance
                and getattr(sample,'source_session',None)==port.ingress.receipt['source_session']):
            port.receive(sample)


def publisher_identity(gid):
    if not isinstance(gid,(bytes,bytearray,list,tuple)) or len(gid)!=24:
        raise ValueError('24-byte ROS publisher GID required')
    if any(type(value) is not int or not 0<=value<=255 for value in gid) or not any(gid):
        raise ValueError('nonzero publisher GID required')
    return bytes(gid).hex()


class RosNavigationSource:
    def __init__(self,node,ingress,*,sample_topic,tap_instance_id):
        from rosdemo_task_interfaces.msg import VelocitySourceSample
        from rclpy.qos import QoSProfile,ReliabilityPolicy,HistoryPolicy,DurabilityPolicy
        from framework.authority_protocol import identifier
        if not isinstance(sample_topic,str) or not sample_topic.startswith('/') or sample_topic=='/cmd_vel':
            raise ValueError('explicit observation topic required')
        if node.resolve_topic_name(sample_topic)=='/cmd_vel':raise ValueError('observation remap forbidden')
        self.node,self.ingress=node,ingress
        self.instance=identifier(tap_instance_id)
        self.lock=threading.RLock();self.closed=False
        self.sequences={'raw':-1,'guarded':-1}
        qos=QoSProfile(depth=1,reliability=ReliabilityPolicy.BEST_EFFORT,
                       history=HistoryPolicy.KEEP_LAST,durability=DurabilityPolicy.VOLATILE)
        topic=node.resolve_topic_name(sample_topic)
        with _BUS_LOCK:
            buses=getattr(node,'_foundation_velocity_source_buses',None)
            if buses is None:
                buses={};node._foundation_velocity_source_buses=buses
            if not isinstance(buses,dict):raise ValueError('runtime source bus registry invalid')
            if topic not in buses:
                if len(buses)>=8:raise ValueError('runtime source bus capacity reached')
                buses[topic]=_SourceBus(node,topic,VelocitySourceSample,qos)
            self.bus=buses[topic]
            if not isinstance(self.bus,_SourceBus):raise ValueError('runtime source bus invalid')
            self.bus.claim(self)
        self.subscription=self.bus.subscription

    def receive(self,sample):
        with self.lock:
            if self.closed:return
            self._receive(sample)

    def _receive(self,sample):
        import math
        try:
            if (sample.schema_version!=1 or sample.tap_instance_id!=self.instance
                    or sample.source_session!=self.ingress.receipt['source_session']
                    or sample.source_kind not in self.sequences
                    or sample.source_sequence<=self.sequences[sample.source_kind]):
                raise ValueError('observation identity or sequence changed')
            self.sequences[sample.source_kind]=sample.source_sequence
            endpoint=publisher_identity(bytes(sample.publisher_gid))
            msg=sample.velocity
            if (not all(math.isfinite(v) for v in (msg.linear.x,msg.angular.z))
                    or any(v!=0. for v in (msg.linear.y,msg.linear.z,msg.angular.x,msg.angular.y))):
                raise ValueError('finite planar velocity required')
            observer=getattr(self.ingress,'observe_velocity',None)
            if observer is not None:
                observer(sample.source_kind,endpoint,sample.source_timestamp_ns,
                         linear=msg.linear.x,angular=msg.angular.z)
            if sample.source_kind=='raw':self.ingress.raw(endpoint,sample.source_timestamp_ns)
            else:self.ingress.guarded(endpoint,sample.source_timestamp_ns,linear=msg.linear.x,angular=msg.angular.z)
        except Exception:
            self.ingress.retire('ROS_SOURCE_OBSERVATION_INVALID')

    def close(self):
        with self.lock:
            if self.closed:return
            self.closed=True
        self.bus.release(self)
        self.ingress.retire()
