"""Read-only startup observation; never enables a supervisor or sends a goal."""
import json
import math
import time

import rclpy
from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from std_srvs.srv import Trigger


def observe(kind):
    if kind not in ('stack_startup', 'vision_startup'):
        raise ValueError('Unsupported startup observation')
    rclpy.init(args=[])
    node = rclpy.create_node('runtime_startup_probe')
    seen = {}
    counts = {}
    def save(key, msg):
        seen[key] = (time.monotonic(), msg)
        counts[key] = counts.get(key, 0)+1
    subs = []
    if kind == 'stack_startup':
        subs.append(node.create_subscription(String, '/exploration/state', lambda m: save('state', m),
                    QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)))
        subs.append(node.create_subscription(JointState, '/joint_states', lambda m: save('wheels', m), qos_profile_sensor_data))
        client = node.create_client(Trigger, '/navigation/startup_ready')
    else:
        subs.append(node.create_subscription(String, '/perception/objects', lambda m: save('objects', m), 10))
    try:
        end = time.monotonic()+3
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=.05)
        issues = []
        def fresh(key, age):
            return key in seen and time.monotonic()-seen[key][0] <= age
        if kind == 'stack_startup':
            if not client.service_is_ready():
                issues.append('导航启动检查服务尚未就绪')
            else:
                future = client.call_async(Trigger.Request())
                rclpy.spin_until_future_complete(node, future, timeout_sec=1)
                if not future.done() or future.exception() or not getattr(future.result(), 'success', False):
                    issues.append('导航启动检查未确认成功')
                if not future.done():
                    future.cancel()
            try:
                state = json.loads(seen['state'][1].data)
                if not fresh('state', 1.6) or counts.get('state', 0)<2 or not isinstance(state, dict):
                    raise ValueError()
                if state.get('enabled') is not False:
                    issues.append('监督器未确认暂停')
                if state.get('external_navigation') is not True:
                    issues.append('监督器不是外部导航模式')
                if state.get('ready_error') != '':
                    issues.append('安全门控：'+str(state.get('ready_error', '状态缺失')))
            except (KeyError, ValueError, TypeError):
                issues.append('缺少新鲜有效的安全门控状态')
            wheels = seen.get('wheels', (0, None))[1]
            if not fresh('wheels', .5) or len(wheels.velocity) != 4 or any(not math.isfinite(v) or abs(v)>1e-6 for v in wheels.velocity):
                issues.append('未确认四轮静止')
        else:
            try:
                result = json.loads(seen['objects'][1].data)
                age = (node.get_clock().now().nanoseconds-result['stamp_ns'])/1e9
                if not fresh('objects', 1) or result.get('status') != 'ok' or not 0<=age<1:
                    raise ValueError()
            except (KeyError, ValueError, TypeError, AttributeError):
                issues.append('尚无新鲜识别结果；无需画面中已有目标')
        return {'ready': not issues, 'issues': issues, 'task': kind,
                'checked_unix_s': time.time(), 'motion_submitted': False}
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
