"""Read-only native map/TF observations for one new zero-only SLAM session.

Construct explicitly on the runtime's own node; no CLI, goals, velocity or
stack startup. Graph identity is cooperative discovery, not DDS authentication.
The owner stops/joins its executor before destroying this adapter.
"""
import copy
import hashlib
import math
import threading
import time

from framework.authority_protocol import AuthorityError,identifier,number
from framework.mapping_publishers import read_mapping_session


class RosMappingBootstrapObserver:
    def __init__(self,node,*,session_id,boot_id,zero_supplier,map_topic='/map',
                 clock=time.monotonic,wall_clock=time.time):
        from nav_msgs.msg import OccupancyGrid
        from rclpy.qos import QoSProfile,DurabilityPolicy,ReliabilityPolicy
        from tf2_ros import Buffer,TransformListener
        self.node=node;self.session=identifier(session_id);self.boot_id=identifier(boot_id)
        if not callable(zero_supplier):raise ValueError('independent zero-output and wheel collector required')
        if not isinstance(map_topic,str) or not map_topic.startswith('/') or map_topic=='/cmd_vel':
            raise ValueError('explicit map observation topic required')
        self.map_topic=node.resolve_topic_name(map_topic)
        if self.map_topic=='/cmd_vel':raise ValueError('map observation cannot use velocity topic')
        self.zero_supplier=zero_supplier;self.clock=clock;self.wall_clock=wall_clock
        self.lock=threading.RLock();self.closed=False;self.error=None;self.error_detail=None;self.record=None;self.session_endpoints=None
        self.born=self.last_now=number(clock(),'mapping observer start')
        self.offset=number(wall_clock(),'mapping observer wall')-self.born
        self.buffer=Buffer();self.listener=TransformListener(self.buffer,node)
        try:
            qos=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL,reliability=ReliabilityPolicy.RELIABLE)
            self.subscription=node.create_subscription(OccupancyGrid,self.map_topic,self._map,qos)
        except BaseException:
            self.listener.unregister();raise

    def _now(self):
        now=number(self.clock(),'mapping observer monotonic')
        if now<self.last_now or abs(number(self.wall_clock(),'mapping observer wall')-now-self.offset)>.05:
            self.error='MAPPING_OBSERVER_CLOCK_CHANGED'
        self.last_now=max(now,self.last_now)
        if self.error:raise AuthorityError(self.error)
        return now

    def _publishers(self):
        return read_mapping_session(lambda topic:self.node.get_publishers_info_by_topic(
            self.map_topic if topic=='/map' else topic))

    def _generated(self,stamp):
        if (type(stamp.sec) is not int or type(stamp.nanosec) is not int
                or stamp.sec<0 or not 0<=stamp.nanosec<1000000000):
            raise ValueError('valid native timestamp required')
        return stamp.sec+stamp.nanosec/1e9-self.offset

    def _map(self,msg):
        try:
            with self.lock:
                if self.closed:return
                now=self._now()
                generated=self._generated(msg.header.stamp)
                if generated<self.born:return  # Historical transient sample is not fresh.
            info=msg.info;p=info.origin.position;q=info.origin.orientation
            if (msg.header.frame_id!='map' or type(info.width) is not int or type(info.height) is not int
                    or not 0<info.width*info.height<=1000000 or len(msg.data)!=info.width*info.height
                    or not math.isfinite(info.resolution) or info.resolution<=0
                    or not all(math.isfinite(v) for v in (p.x,p.y,p.z,q.x,q.y,q.z,q.w))
                    or not .99<=q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w<=1.01
                    or len(msg.data)==0 or min(msg.data)<-1 or max(msg.data)>100 or 0 not in msg.data):
                raise ValueError('usable bounded map required')
            before=self._publishers()
            from rclpy.serialization import serialize_message
            # Digest the actual received native message. This is a message
            # revision, not a saved map bundle hash or proof of SLAM memory.
            revision=hashlib.sha256(serialize_message(msg)).hexdigest()
            if self._publishers()!=before:raise AuthorityError('MAPPING_PUBLISHERS_CHANGED')
            with self.lock:
                if self.closed:return
                self._now()
                if self.session_endpoints is not None and before!=self.session_endpoints:
                    raise AuthorityError('MAPPING_PUBLISHERS_CHANGED')
                if self.record and generated<self.record['generated']:
                    raise AuthorityError('MAPPING_SOURCE_CLOCK_REGRESSED')
                if self.record and generated==self.record['generated']:
                    if revision!=self.record['revision']:raise AuthorityError('MAPPING_SOURCE_STAMP_REUSED')
                    return
                self.session_endpoints=before
                self.record=dict(generated=generated,revision=revision,publishers=before)
        except Exception as exc:
            with self.lock:
                if self.error is None:self.error=getattr(exc,'code','MAPPING_OBSERVATION_INVALID')
                if getattr(self,'error_detail',None) is None:
                    self.error_detail=dict(type=type(exc).__name__,message=str(exc)[:256])

    def observe(self,startup):
        with self.lock:
            if self.closed:raise AuthorityError('MAPPING_OBSERVER_CLOSED')
            self._now();row=copy.deepcopy(self.record)
            if startup.get('session_id')!=self.session or startup.get('boot_id')!=self.boot_id:
                raise AuthorityError('MAPPING_OBSERVER_SESSION_CHANGED')
            if row is None:raise AuthorityError('MAPPING_FIRST_MAP_UNAVAILABLE')
        publishers=self._publishers()
        if publishers!=row['publishers']:raise AuthorityError('MAPPING_PUBLISHERS_CHANGED')
        from rclpy.time import Time
        transform=self.buffer.lookup_transform('map','base_footprint',Time())
        p=transform.transform.translation;q=transform.transform.rotation
        if (not all(math.isfinite(v) for v in (p.x,p.y,p.z,q.x,q.y,q.z,q.w))
                or not .99<=q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w<=1.01
                or abs(q.x)+abs(q.y)>.001):
            raise ValueError('finite planar departure transform required')
        zero=self.zero_supplier(startup['change_id'])
        if self._publishers()!=publishers:raise AuthorityError('MAPPING_PUBLISHERS_CHANGED')
        with self.lock:
            if self.closed:raise AuthorityError('MAPPING_OBSERVER_CLOSED')
            now=self._now()
            return dict(schema_version=1,change_id=startup['change_id'],boot_id=self.boot_id,
                session_id=self.session,publisher_session=publishers,map_frame='map',base_frame='base_footprint',
                map_revision=row['revision'],map_generated_monotonic_s=row['generated'],
                tf_generated_monotonic_s=self._generated(transform.header.stamp),generated_monotonic_s=now,
                departure_pose=[p.x,p.y,math.atan2(2*q.w*q.z,1-2*q.z*q.z)],zero=copy.deepcopy(zero))

    def close(self):
        # Called by the sole owner after its executor has stopped and joined.
        with self.lock:self.closed=True
        self.node.destroy_subscription(self.subscription)
        self.listener.unregister()
