"""Read-only ROS adapter for RuntimeControlObservations; explicit construction.

No executable main, publisher, service client, stack startup or fallback. The
owning runtime executor spins this node and owns its teardown. Graph binding
is cooperative evidence, not per-message DDS authentication on Humble rclpy.
"""
import math
from framework.authority_protocol import decode, integer
from runtime.control_observations import RuntimeControlObservations, endpoint


DEFAULT_TOPICS = dict(scan='/scan', odom='/odom', wheels='/joint_states',
    safety='/exploration/state', output='/motion_authority/output_state', cmd_vel='/cmd_vel')


class RosControlObserver:
    def __init__(self, node, store, *, localization_current, topics=None, wheel_names):
        from nav_msgs.msg import Odometry
        from sensor_msgs.msg import LaserScan, JointState
        from std_msgs.msg import String
        from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
        from tf2_ros import Buffer, TransformListener
        if not isinstance(store, RuntimeControlObservations) or not callable(localization_current):
            raise ValueError('explicit independent observation store and localization supplier required')
        if (not isinstance(wheel_names, (list, tuple)) or len(wheel_names) != 4
                or len(set(wheel_names)) != 4 or any(not isinstance(n, str) or not n for n in wheel_names)):
            raise ValueError('deployed four wheel joint names required')
        self.node, self.store, self.current = node, store, localization_current
        self.wheel_names = tuple(wheel_names)
        self.topics = dict(DEFAULT_TOPICS if topics is None else topics)
        if (set(self.topics) != set(DEFAULT_TOPICS) or any(not isinstance(t, str) or not t.startswith('/') for t in self.topics.values())
                or len(set(self.topics.values())) != len(self.topics)):
            raise ValueError('distinct explicit observation topics required')
        resolved = {key: node.resolve_topic_name(topic) for key, topic in self.topics.items()}
        if len(set(resolved.values())) != len(resolved) or any(t == '/cmd_vel' for key,t in resolved.items() if key != 'cmd_vel'):
            raise ValueError('observation remap onto command endpoint forbidden')
        self.topics = resolved
        self.closed = False
        self.safety_sequence = -1
        self.buffer = Buffer()
        self.listener = TransformListener(self.buffer, node)
        self.subscriptions = []
        self.timer = None
        try:
            latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            for key, kind, callback, qos in (
                    ('scan', LaserScan, self.scan, qos_profile_sensor_data),
                    ('odom', Odometry, self.odom, qos_profile_sensor_data),
                    ('wheels', JointState, self.wheels, qos_profile_sensor_data),
                    ('safety', String, self.safety, latched), ('output', String, self.output, 1)):
                self.subscriptions.append(node.create_subscription(kind, self.topics[key], callback, qos))
            self.timer = node.create_timer(.05, self.inspect)
        except BaseException:
            self.close(); raise

    def _fault(self, reason):
        if not self.closed: self.store.invalidate(reason)

    def _observe(self, kind, value, *, stamp=None, monotonic=None):
        if self.closed: return
        if stamp is not None:
            integer(stamp, 'source timestamp', minimum=1)
            generated = stamp / 1e9 - self.store.offset
        else: generated = monotonic
        # A newly attached subscriber may get pre-construction transient-local
        # or queued data. Discard it without changing any freshness/evidence.
        if type(generated) in (int,float) and generated < self.store.born: return
        self.store.observe(kind, value, source_timestamp_ns=stamp, generated_monotonic_s=monotonic)

    @staticmethod
    def stamp(message):
        return message.header.stamp.sec * 1000000000 + message.header.stamp.nanosec

    def scan(self, msg):
        try:
            if (not msg.header.frame_id or not math.isfinite(msg.range_min) or not math.isfinite(msg.range_max)
                    or not 0 <= msg.range_min < msg.range_max
                    or not any(math.isfinite(r) and msg.range_min <= r <= msg.range_max for r in msg.ranges)):
                raise ValueError('scan has no usable range')
            self._observe('scan', {'valid': True}, stamp=self.stamp(msg))
        except Exception: self._fault('CONTROL_SCAN_INVALID')

    def odom(self, msg):
        try:
            pose, velocity = msg.pose.pose, msg.twist.twist
            values = [getattr(pose.position,k) for k in ('x','y','z')]
            values += [getattr(pose.orientation,k) for k in ('x','y','z','w')]
            values += [getattr(v,k) for v in (velocity.linear,velocity.angular) for k in ('x','y','z')]
            norm = sum(getattr(pose.orientation,k)**2 for k in ('x','y','z','w'))
            if (msg.header.frame_id != 'odom' or msg.child_frame_id != 'base_footprint'
                    or not all(math.isfinite(v) for v in values) or not .99 <= norm <= 1.01):
                raise ValueError('invalid odometry frame or values')
            self._observe('odom', {'valid': True}, stamp=self.stamp(msg))
        except Exception: self._fault('CONTROL_ODOM_INVALID')

    def wheels(self, msg):
        try:
            if tuple(msg.name) != self.wheel_names: raise ValueError('deployed wheel order changed')
            self._observe('wheels', list(msg.velocity), stamp=self.stamp(msg))
        except Exception: self._fault('CONTROL_WHEELS_INVALID')

    def safety(self, msg):
        try:
            value = decode(msg.data.encode())
            observation = value['control_observation']
            if type(value['status_schema_version']) is not int or value['status_schema_version'] != 2:
                raise ValueError('unsupported supervisor state')
            if type(observation['schema_version']) is not int or observation['schema_version'] != 1:
                raise ValueError('unsupported supervisor observation')
            sequence = integer(observation['sequence'], 'supervisor sequence')
            if sequence <= self.safety_sequence: raise ValueError('supervisor report replay')
            healthy_error = value['ready_error'] is None or value['ready_error'] == ''
            healthy = healthy_error and value['ready_error_code'] == 'NONE'
            if not healthy and 'safety' not in self.store.values: return
            self._observe('safety', dict(ready=healthy, enabled=value['enabled'],
                motion_output=value['motion_output'], external_navigation=value['external_navigation'],
                session=observation['session']), monotonic=observation['generated_monotonic_s'])
            self.safety_sequence = sequence
        except Exception: self._fault('CONTROL_SUPERVISOR_INVALID')

    def output(self, msg):
        if self.closed:return
        try:
            value = decode(msg.data.encode())
            if type(value['schema_version']) is not int or value['schema_version'] != 1:
                raise ValueError('unsupported final output observation')
            if value['ready'] is False and 'output' not in self.store.values: return
            self._observe('output', {key: value[key] for key in ('ready','authority_generation','boot_id','publisher_endpoint')},
                monotonic=value['received_monotonic_s'])
            self.store.observe_publication(value.get('publication'))
        except Exception: self._fault('CONTROL_OUTPUT_INVALID')

    def inspect(self):
        if self.closed: return
        try:
            identities = {}
            for key, topic in self.topics.items():
                infos = self.node.get_publishers_info_by_topic(topic)
                if len(infos) != 1:
                    if self.store.endpoints is not None: self._fault('CONTROL_OBSERVATION_GRAPH_CONFLICT')
                    return
                identities[key] = endpoint(bytes(infos[0].endpoint_gid).hex())
            self.store.graph(identities)
            current = self.current()
            if current != self.store.expected:
                self._fault('CONTROL_OBSERVATION_CONTEXT_CHANGED'); return
            from rclpy.time import Time
            transform = self.buffer.lookup_transform('map', 'base_footprint', Time())
            p, q = transform.transform.translation, transform.transform.rotation
            if (not all(math.isfinite(v) for v in (p.x,p.y,p.z,q.x,q.y,q.z,q.w))
                    or not .99 <= q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w <= 1.01):
                raise ValueError('invalid localization transform')
            self._observe('tf', dict(valid=True, localization_epoch=current['localization_epoch']), stamp=self.stamp(transform))
        except Exception as exc:
            # Initial TF discovery may be incomplete; missing transforms never
            # manufacture readiness. Once bound, stale source TTL still fails.
            if type(exc).__name__ not in ('LookupException','ConnectivityException','ExtrapolationException'):
                self._fault('CONTROL_OBSERVATION_INSPECTION_FAILED')

    def close(self):
        """Runtime owner calls after stopping/joining its ROS executor.

        This service-lifetime adapter is not a per-task resource. A task
        cancellation must not concurrently destroy its ROS subscriptions.
        """
        self.closed = True
        if self.timer is not None: self.node.destroy_timer(self.timer); self.timer = None
        for sub in self.subscriptions: self.node.destroy_subscription(sub)
        self.subscriptions = []
        self.listener.unregister()
