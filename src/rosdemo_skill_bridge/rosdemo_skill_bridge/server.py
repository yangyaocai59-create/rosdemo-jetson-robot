"""Opt-in ROS Action facade; all real work remains in the HTTP task manager.

ROS 2 discovery alone is not authentication. Do not enable on an untrusted
ROS network; goals are rejected by default, including after restart.
"""
import json
import os
import sys
import threading
from pathlib import Path

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rosdemo_task_interfaces.action import RobotTask
from .core import LocalBackend, run_task

tools = Path(os.environ.get('ROSDEMO_WORKSPACE', Path.home()/'rosdemo_jetson_ws'))/'tools'
sys.path.insert(0, str(tools))
from framework.schema_v1 import validate_legacy_task_request


def parse_request(text):
    if not isinstance(text, str) or len(text.encode('utf-8')) > 4096:
        raise ValueError('invalid request size')
    payload = json.loads(text)
    validate_legacy_task_request(payload)
    if 'start_deadline_monotonic_s' in payload or 'owner_nonce' in payload:
        raise ValueError('bridge controls the start deadline and admission identity')
    if payload.get('task') not in ('map_room','find_bottle','find_object','resume_search','return_home'):
        raise ValueError('unsupported task')
    if payload.get('allow_motion') is not True:
        raise ValueError('explicit motion confirmation required')
    if not isinstance(payload.get('request_id'), str) or not 8 <= len(payload['request_id']) <= 100:
        raise ValueError('invalid request id')
    if payload.get('task') == 'map_room' and payload.get('new_map_confirmed') is not True:
        raise ValueError('new map confirmation required')
    return payload


class _Cancellation:
    def __init__(self, goal_handle): self.goal_handle=goal_handle; self.timeout=threading.Event()
    def is_set(self): return self.timeout.is_set() or self.goal_handle.is_cancel_requested
    def set(self): self.timeout.set()


class Bridge(Node):
    def __init__(self):
        super().__init__('rosdemo_task_action_bridge')
        self.declare_parameter('allow_motion_goals', False)
        self.declare_parameter('manager_port', 8083)
        self.declare_parameter('max_seconds', 1200.0)
        self.declare_parameter('cancel_grace_seconds', 60.0)
        self.enabled = self.get_parameter('allow_motion_goals').value is True
        self.max_seconds = float(self.get_parameter('max_seconds').value)
        self.cancel_grace = float(self.get_parameter('cancel_grace_seconds').value)
        if not 1 <= self.max_seconds <= 1800 or not 1 <= self.cancel_grace <= 120:
            raise ValueError('bridge deadline parameters out of range')
        self.backend = LocalBackend(port=self.get_parameter('manager_port').value)
        self.server = ActionServer(self, RobotTask, 'robot_task', execute_callback=self.execute,
                                   goal_callback=self.goal, cancel_callback=self.cancel,
                                   callback_group=ReentrantCallbackGroup())
        self.get_logger().info('Action bridge started; motion goals '+('explicitly enabled' if self.enabled else 'disabled'))

    def goal(self, goal):
        if not self.enabled: return GoalResponse.REJECT
        try: parse_request(goal.request_json)
        except (ValueError, TypeError, KeyError): return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def cancel(self, _): return CancelResponse.ACCEPT

    def execute(self, goal_handle):
        payload = parse_request(goal_handle.request.request_json)
        def feedback(value):
            msg = RobotTask.Feedback()
            msg.status_json = json.dumps(value, ensure_ascii=False, allow_nan=False)
            goal_handle.publish_feedback(msg)
        try:
            value = run_task(self.backend, payload, _Cancellation(goal_handle), feedback,
                             max_seconds=self.max_seconds, cancel_grace_s=self.cancel_grace)
        except Exception as exc:
            value = {'bridge_state':'interrupted', 'reason':type(exc).__name__,
                     'request_id':payload['request_id'], 'stopped_verified':None}
        result = RobotTask.Result()
        result.result_json = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if value['bridge_state'] == 'succeeded': goal_handle.succeed()
        elif value['bridge_state'] == 'cancelled': goal_handle.canceled()
        else: goal_handle.abort()
        return result


def main(args=None):
    rclpy.init(args=args)
    node = Bridge()
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)
    try: executor.spin()
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__': main()
