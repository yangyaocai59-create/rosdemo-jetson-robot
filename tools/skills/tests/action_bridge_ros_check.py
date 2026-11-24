"""Isolated ROS action test with an in-memory manager; never starts hardware."""
import json
import threading
import time
import unittest

import rclpy
from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rosdemo_task_interfaces.action import RobotTask
from rosdemo_skill_bridge.server import Bridge


def wait(future, timeout=8):
    until=time.monotonic()+timeout
    while not future.done() and time.monotonic()<until: time.sleep(.01)
    if not future.done(): raise TimeoutError('isolated action future timed out')
    return future.result()


class FakeBackend:
    def __init__(self): self.cancelled=False;self.submissions=0
    def submit(self, request): self.submissions+=1;self.owner_nonce=request['owner_nonce'];return {'id':'fake-task','duplicate':False}
    def capabilities(self):return {'schema_version':1,'scoped_preparation_cancel':True,'start_deadline_monotonic':True,'local_task_owner':True,'ownership_bound_submission_v1':True}
    def request_status(self, request_id, owner_nonce=None):return {'accepted':bool(self.submissions),'task_id':'fake-task' if self.submissions else None,'owned_by_caller':bool(owner_nonce and owner_nonce==getattr(self,'owner_nonce',None))}
    def cancel_preparing(self, request_id, owner_nonce):pass
    def cancel_task(self, task_id, owner_nonce):
        assert owner_nonce==self.owner_nonce
        self.cancelled=True
    def status(self):
        return {'motion_ownership':{'state':'free','record':None},'current':{'id':'fake-task','state':'finished' if self.cancelled else 'observing',
                           'message':'fake only','cancel_requested':self.cancelled,
                           'result':{'stopped_verified':True,'cancelled':True} if self.cancelled else None}}


class ActionBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.bridge=Bridge();cls.backend=FakeBackend();cls.bridge.backend=cls.backend
        cls.node=Node('isolated_action_bridge_test')
        cls.client=ActionClient(cls.node, RobotTask, 'robot_task')
        cls.executor=MultiThreadedExecutor(num_threads=4)
        cls.executor.add_node(cls.bridge);cls.executor.add_node(cls.node)
        cls.thread=threading.Thread(target=cls.executor.spin,daemon=True);cls.thread.start()
        assert cls.client.wait_for_server(timeout_sec=5)
    @classmethod
    def tearDownClass(cls):
        cls.executor.shutdown(timeout_sec=5);cls.thread.join(5)
        cls.node.destroy_node();cls.bridge.destroy_node();rclpy.try_shutdown()
    def test_disabled_by_default_and_cancelled_after_stop_evidence(self):
        goal=RobotTask.Goal()
        goal.request_json=json.dumps({'task':'find_bottle','request_id':'request-123','allow_motion':True})
        rejected=wait(self.client.send_goal_async(goal))
        self.assertFalse(rejected.accepted);self.assertEqual(self.backend.submissions,0)
        self.bridge.enabled=True
        invalid=RobotTask.Goal();invalid.request_json=json.dumps({'task':'shell','request_id':'request-456','allow_motion':True})
        self.assertFalse(wait(self.client.send_goal_async(invalid)).accepted)
        accepted=wait(self.client.send_goal_async(goal));self.assertTrue(accepted.accepted)
        for _ in range(200):
            if self.backend.submissions:break
            time.sleep(.01)
        self.assertEqual(self.backend.submissions,1)
        response=wait(accepted.cancel_goal_async());self.assertTrue(response.goals_canceling)
        finished=wait(accepted.get_result_async())
        value=json.loads(finished.result.result_json)
        self.assertEqual(finished.status,GoalStatus.STATUS_CANCELED)
        self.assertTrue(value['stopped_verified'])
        self.assertEqual(len(self.node.get_publishers_info_by_topic('/cmd_vel')),0)


if __name__=='__main__':unittest.main()
