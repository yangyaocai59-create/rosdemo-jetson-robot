"""Injected native ROS forwarding; importing this file initializes no ROS.

Attach to a node serviced by an executor separate from the coordinator worker.
Never spin the same node from callbacks. Manager supplies the coordinator and
fresh stop/authorization collectors; there is no standalone permissive server.
"""
import math
import threading
from .endpoints import endpoint_plan


class NativeLocalizationPort:
    def __init__(self, node, *, private_prefix, resolve_map, timeout_s=3.):
        from geometry_msgs.msg import PoseWithCovarianceStamped
        from std_srvs.srv import Empty
        from slam_toolbox.srv import DeserializePoseGraph, Pause
        from rclpy.callback_groups import ReentrantCallbackGroup
        if type(timeout_s) not in (int, float) or not math.isfinite(timeout_s) or not .01 <= timeout_s <= 10:
            raise ValueError('bounded native timeout required')
        self.node, self.resolve_map, self.timeout = node, resolve_map, timeout_s
        self.plan = endpoint_plan(private_prefix)
        for kind,row in self.plan.items():
            resolve = node.resolve_topic_name if kind == 'initial_pose' else node.resolve_service_name
            if resolve(row['native']) != row['native']:
                raise ValueError('native localization endpoint remapping is forbidden')
        self.group = ReentrantCallbackGroup()
        self.types = dict(initial_pose=PoseWithCovarianceStamped, load_map=DeserializePoseGraph,
                          reset=Empty, pause_measurements=Pause)
        self.publisher = node.create_publisher(PoseWithCovarianceStamped,
            self.plan['initial_pose']['native'], 1)
        self.clients = {kind: node.create_client(self.types[kind], self.plan[kind]['native'],
                        callback_group=self.group) for kind in ('load_map','reset','pause_measurements')}

    @staticmethod
    def pose(payload):
        if not isinstance(payload, dict) or set(payload) != {'frame','x','y','yaw'} or payload['frame'] != 'map':
            raise ValueError('explicit planar map pose required')
        for key in ('x','y','yaw'):
            if type(payload[key]) not in (int,float) or not math.isfinite(payload[key]):
                raise ValueError('finite map pose required')
        return payload

    def apply(self, operation, payload):
        if operation == 'initial_pose':
            p = self.pose(payload)
            message = self.types[operation]()
            message.header.frame_id = 'map'
            message.header.stamp = self.node.get_clock().now().to_msg()
            message.pose.pose.position.x, message.pose.pose.position.y = float(p['x']), float(p['y'])
            message.pose.pose.orientation.z = math.sin(p['yaw']/2)
            message.pose.pose.orientation.w = math.cos(p['yaw']/2)
            # Enqueue acknowledgement only, not a receipt from SLAM memory.
            self.publisher.publish(message)
            return dict(operation=operation, native_enqueued=True, memory_ack_verified=False)
        if operation not in self.clients: raise ValueError('unsupported native operation')
        request = self.types[operation].Request()
        if operation == 'load_map':
            if set(payload) != {'map_ref','pose'}: raise ValueError('map reference and pose required')
            p = self.pose(payload['pose'])
            # Trusted catalog callback validates identity, allowed files and
            # bundle hash; public callers cannot supply arbitrary filenames.
            request.filename = self.resolve_map(payload['map_ref'])
            request.match_type = request.LOCALIZE_AT_POSE
            request.initial_pose.x, request.initial_pose.y = float(p['x']), float(p['y'])
            request.initial_pose.theta = float(p['yaw'])
        elif payload != {}:
            raise ValueError('empty native request required')
        client = self.clients[operation]
        if not client.wait_for_service(timeout_sec=self.timeout):
            raise RuntimeError('native localization service unavailable')
        future = client.call_async(request)
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        if not done.wait(self.timeout):
            # A timeout is unknown, not permission to retry the mutation.
            raise RuntimeError('native localization response unknown')
        response = future.result()
        if response is None: raise RuntimeError('native localization response missing')
        return dict(operation=operation, service_response_received=True, memory_ack_verified=False,
                    paused=response.status if operation == 'pause_measurements' else None)


class ControlledLocalizationIngress:
    """Public endpoints all enter one finite queue and the same coordinator.

    Native SLAM must use native_remappings() from endpoints.py. The Manager's
    trusted controller owns confirmation/collector injection and calls close.
    A native service response acknowledges application only; it never confirms
    alignment or resumes a previous task. There is no public READY setter.
    """
    def __init__(self, node, coordinator, *, resolve_map_request, report=None, public_prefix=''):
        import queue
        from geometry_msgs.msg import PoseWithCovarianceStamped
        from std_srvs.srv import Empty
        from slam_toolbox.srv import DeserializePoseGraph, Pause
        from rclpy.task import Future
        from rclpy.callback_groups import ReentrantCallbackGroup
        self.node, self.coordinator = node, coordinator
        self.queue = queue.Queue(maxsize=1)
        self.report = report or (lambda _: None)
        self.closed = threading.Event()
        self.Future = Future
        self.resolve_map_request = resolve_map_request
        if public_prefix: endpoint_plan(public_prefix)
        group = ReentrantCallbackGroup()
        self.sub = node.create_subscription(PoseWithCovarianceStamped, public_prefix+'/initialpose',
                                           self._pose, 1, callback_group=group)
        async def reset(request, response):
            await self.submit('reset', {})
            return response
        async def pause(request, response):
            row = await self.submit('pause_measurements', {})
            response.status = row['native_ack']['paused']
            return response
        async def load(request, response):
            # Trusted catalog maps filename to immutable map identity. Freeze
            # the permitted native mode; do not forward arbitrary match_type.
            if request.match_type != request.LOCALIZE_AT_POSE:
                raise ValueError('controlled loading requires LOCALIZE_AT_POSE')
            payload = dict(map_ref=self.resolve_map_request(request.filename),
                           pose=dict(frame='map', x=request.initial_pose.x,
                                     y=request.initial_pose.y, yaw=request.initial_pose.theta))
            NativeLocalizationPort.pose(payload['pose'])
            await self.submit('load_map', payload)
            return response
        self.services = [node.create_service(typ, public_prefix+endpoint, callback, callback_group=group)
            for typ, endpoint, callback in (
                (Empty, '/slam_toolbox/clear_localization_buffer', reset),
                (Pause, '/slam_toolbox/pause_new_measurements', pause),
                (DeserializePoseGraph, '/slam_toolbox/deserialize_map', load))]
        self.worker = threading.Thread(target=self._work, daemon=True, name='localization-change')
        self.worker.start()

    def _pose(self, msg):
        try:
            q, p = msg.pose.pose.orientation, msg.pose.pose.position
            values = [p.x, p.y, p.z, q.x, q.y, q.z, q.w, *msg.pose.covariance]
            if (msg.header.frame_id != 'map' or not all(math.isfinite(v) for v in values)
                    or abs(sum(v*v for v in (q.x,q.y,q.z,q.w))-1) > .001
                    or abs(q.x)+abs(q.y) > .001):
                raise ValueError('finite planar map initial pose required')
            yaw = math.atan2(2*q.w*q.z, 1-2*q.z*q.z)
            self.submit('initial_pose', dict(frame='map',x=p.x,y=p.y,yaw=yaw))
        except Exception:
            self.report(dict(state='REJECTED', reason_code='LOCALIZATION_POSE_REJECTED'))

    def submit(self, operation, payload):
        import copy
        import queue
        if self.closed.is_set(): raise RuntimeError('localization ingress closed')
        future = self.Future()
        try:self.queue.put_nowait((operation,copy.deepcopy(payload),future))
        except queue.Full: raise RuntimeError('localization change queue busy') from None
        return future

    def _work(self):
        import queue
        while not self.closed.is_set():
            try:operation,payload,future = self.queue.get(timeout=.1)
            except queue.Empty:continue
            try:
                result = self.coordinator.execute(operation,payload)
                self._report(result)
                if not future.done(): future.set_result(result)
            except Exception as exc:
                if not future.done(): future.set_exception(exc)
                self._report(dict(state='FAULT', reason_code=getattr(exc,'code','LOCALIZATION_CHANGE_FAILED')))

    def _report(self, value):
        try: self.report(value)
        except Exception:
            # A diagnostics consumer must not kill the only change worker.
            self.node.get_logger().error('Localization status delivery failed')

    def close(self, timeout_s=1.):
        import queue
        self.closed.set()
        self.coordinator.close()
        while True:
            try:_,_,future = self.queue.get_nowait()
            except queue.Empty:break
            if not future.done(): future.set_exception(RuntimeError('localization ingress closed'))
        self.worker.join(timeout_s)
        return not self.worker.is_alive()
