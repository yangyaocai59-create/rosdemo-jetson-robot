"""ROS preview adapter: IPC IO is separated from the output timer.

Deliberately rejects real /cmd_vel output. The existing launch/control chain is
not silently replaced before provenance and device stopping are accepted.
"""
import importlib.util
from pathlib import Path
import sys
import threading
import time
import json
import math


class PublicationJournal:
    """Last completed publish, timed BEFORE publish; never wheel-stop proof.

    IO runs outside the journal lock. While publishing or after an error there
    is no usable receipt. Reading this journal never refreshes source time.
    """
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.lock=threading.Lock();self.sequence=0
        self.last=None;self.busy=False;self.failed=False;self.last_time=None

    def publish(self,velocity,send):
        with self.lock:
            if self.failed or self.busy:raise RuntimeError('output publication unavailable')
            self.last=None
            started=self.clock()
            if (type(started) not in (int,float) or not math.isfinite(started) or started<0
                    or self.last_time is not None and started<self.last_time
                    or not isinstance(velocity,list) or len(velocity)!=6
                    or any(type(v) not in (int,float) or not math.isfinite(v) for v in velocity)):
                self.failed=True;raise ValueError('invalid publication evidence')
            values=list(velocity);self.busy=True;self.sequence+=1
        try:
            send()
            completed=self.clock()
            if type(completed) not in (int,float) or not math.isfinite(completed) or completed<started:
                raise ValueError('publication clock regressed')
            with self.lock:
                self.last_time=completed
                self.last=dict(schema_version=1,sequence=self.sequence,
                    generated_monotonic_s=started,velocity=values)
        except BaseException:
            with self.lock:self.failed=True;self.last=None
            raise
        finally:
            with self.lock:self.busy=False

    def snapshot(self):
        with self.lock:
            if self.busy or self.failed or self.last is None:return None
            return dict(self.last,velocity=list(self.last['velocity']))


def validate_output(value,*,controlled=False):
    if controlled:
        if value!='/cmd_vel':raise ValueError('controlled final output must resolve to /cmd_vel')
        return value
    if not isinstance(value, str) or not value.startswith('/test/foundation/') or value.endswith('/'):
        raise ValueError('isolated /test/foundation/... output required; real motion not admitted')
    return value


def validate_controlled_bootstrap(value,*,authority_generation,boot_id,now):
    """A restarted output must not adopt a previously ACTIVE lease."""
    if (not isinstance(value,dict) or type(value.get('schema_version')) is not int
            or value['schema_version']!=1 or value.get('authority_generation')!=authority_generation
            or value.get('boot_id')!=boot_id or value.get('deployment')!='controlled_runtime_candidate'
            or value.get('state') not in ('BOOT_LOCKED','IDLE') or value.get('context_digest') is not None):
        raise ValueError('controlled authority startup identity/state unverified')
    stamp=value.get('sampled_monotonic_s')
    if type(stamp) not in (int,float) or not 0<=now-stamp<=.1:
        raise ValueError('controlled authority bootstrap stale')
    return True


def main(*,controlled=False):
    import rclpy
    from rclpy.node import Node
    from geometry_msgs.msg import Twist
    from std_msgs.msg import String
    from ament_index_python.packages import get_package_share_directory
    core = Path(get_package_share_directory('rosdemo_motion_guard'))/'core'
    sys.path.insert(0, str(core))
    from framework.authority_ipc import AuthorityClient
    from framework.motion_authority import FinalLeaseGate

    class Guard(Node):
        def __init__(self):
            super().__init__('foundation_lease_guard' if controlled else 'foundation_lease_guard_preview')
            self.declare_parameter('output_topic', '/cmd_vel' if controlled else '/test/foundation/cmd_vel')
            self.declare_parameter('socket_path', '')
            self.declare_parameter('authority_generation', '')
            self.declare_parameter('boot_id', '')
            output = validate_output(self.get_parameter('output_topic').value,controlled=controlled)
            # ROS command-line remaps must not turn this isolated adapter into
            # a real /cmd_vel publisher after parameter validation.
            output = validate_output(self.resolve_topic_name(output),controlled=controlled)
            self.gate = FinalLeaseGate(authority_generation=self.get_parameter('authority_generation').value,
                                      boot_id=self.get_parameter('boot_id').value)
            self.client = AuthorityClient(self.get_parameter('socket_path').value, timeout_s=.05)
            status_topic='/motion_authority/output_state' if controlled else '/test/foundation/output_state'
            if self.resolve_topic_name(status_topic)!=status_topic:
                raise ValueError('authority status remapping forbidden')
            if controlled:
                validate_controlled_bootstrap(self.client.call('snapshot'),
                    authority_generation=self.get_parameter('authority_generation').value,
                    boot_id=self.get_parameter('boot_id').value,now=time.monotonic())
                if self.get_publishers_info_by_topic(output):
                    raise ValueError('existing command publisher prevents final output startup')
            self.publisher = self.create_publisher(Twist, output, 1)
            self.output_topic=output;self.topology_seen=False;self.output_identity=None
            self.status_publisher=self.create_publisher(String,status_topic,1)
            self.stop = threading.Event(); self.lock = threading.Lock()
            self.latest = None
            self.publications=PublicationJournal()
            self.worker = threading.Thread(target=self.poll, name='authority-snapshot-io', daemon=True)
            self.worker.start()
            self.timer = self.create_timer(.02, self.output)

        def poll(self):
            while not self.stop.is_set():
                ready=False
                try:
                    value = self.client.call('snapshot')
                    if controlled and value.get('deployment')!='controlled_runtime_candidate':
                        raise ValueError('authority deployment changed')
                    publishers=self.get_publishers_info_by_topic(self.output_topic)
                    topology=(len(publishers)==1 and publishers[0].node_name==self.get_name()
                              and publishers[0].node_namespace==self.get_namespace())
                    if topology:
                        endpoint=bytes(publishers[0].endpoint_gid).hex()
                        if len(endpoint)!=48 or endpoint=='0'*48:raise ValueError('publisher identity missing')
                        if self.output_identity is not None and endpoint!=self.output_identity:
                            raise ValueError('final output endpoint changed')
                        self.output_identity=endpoint;self.topology_seen=True
                        ready=not self.gate.invalidated
                    elif self.topology_seen:
                        raise ValueError('final output topology changed')
                    else:value=None
                except Exception:
                    value=None
                    if self.topology_seen:self.gate.invalidated=True
                with self.lock: self.latest = value
                status=String();status.data=json.dumps(dict(schema_version=1,ready=ready,
                    authority_generation=self.gate.generation,boot_id=self.gate.boot_id,
                    publisher_endpoint=self.output_identity,received_monotonic_s=time.monotonic(),
                    stopped_verified=None,scope='output_adapter_and_graph_observation',
                    hardware_verified=False,publication=self.publications.snapshot()),allow_nan=False)
                self.status_publisher.publish(status)
                self.stop.wait(.02)

        def output(self):
            with self.lock: value = self.latest
            command = Twist()
            try:
                if value is not None:
                    self.gate.receive(value)
                    command.linear.x, command.angular.z = self.gate.tick()
                else:
                    # IO failure cannot keep a cached nonzero command alive.
                    # Initial discovery starts with no snapshot: hold zero,
                    # without permanently invalidating a never-armed gate.
                    if self.gate.value is not None:
                        self.gate.invalidated = True
            except Exception:
                self.gate.invalidated = True
            velocity=[getattr(part,axis) for part in (command.linear,command.angular) for axis in ('x','y','z')]
            self.publications.publish(velocity,lambda:self.publisher.publish(command))

        def close(self):
            self.stop.set(); self.worker.join(timeout=.15)

    rclpy.init()
    node = None
    try:
        node = Guard(); rclpy.spin(node)
    finally:
        if node is not None: node.close(); node.destroy_node()
        rclpy.try_shutdown()


def main_controlled():
    # A separate entrypoint; preview parameters/remaps cannot opt into this.
    main(controlled=True)
