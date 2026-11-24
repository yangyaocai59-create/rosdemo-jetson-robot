"""Isolated ROS Nav2-action substitute, no device drivers or real command topic."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import rclpy
from action_msgs.msg import GoalStatus
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient,ActionServer,CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from skills.search_flow import run_search
from test_search_flow import result,stop_evidence,strict_policy
from test_bound_adapters import setup_flow


def wait(future,seconds=5):
    end=time.monotonic()+seconds
    while not future.done() and time.monotonic()<end:time.sleep(.005)
    if not future.done():raise TimeoutError('fake Nav2 action timeout')
    return future.result()


class FakeNav(Node):
    def __init__(self):
        super().__init__('isolated_fake_nav2')
        self.goals=[];self.fail_return=False
        self.server=ActionServer(self,NavigateToPose,'/rosdemo_test/fake_nav',execute_callback=self.execute,
                                 cancel_callback=lambda _:CancelResponse.ACCEPT,callback_group=ReentrantCallbackGroup())
    def execute(self,goal):
        x=goal.request.pose.pose.position.x
        self.goals.append(x)
        if self.fail_return and abs(x)<.001:goal.abort()
        else:goal.succeed()
        return NavigateToPose.Result()


class FakeNavFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rclpy.init();cls.server=FakeNav();cls.node=Node('isolated_search_flow')
        cls.client=ActionClient(cls.node,NavigateToPose,'/rosdemo_test/fake_nav')
        cls.executor=MultiThreadedExecutor(num_threads=4)
        cls.executor.add_node(cls.server);cls.executor.add_node(cls.node)
        cls.thread=threading.Thread(target=cls.executor.spin,daemon=True);cls.thread.start()
        assert cls.client.wait_for_server(timeout_sec=5)
    @classmethod
    def tearDownClass(cls):
        cls.executor.shutdown(timeout_sec=5);cls.thread.join(5)
        cls.node.destroy_node();cls.server.destroy_node();rclpy.try_shutdown()
    def invoke(self,fail_return):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        c,_,_,handlers,_,_=setup_flow(Path(temporary.name))
        self.server.fail_return=fail_return;self.server.goals.clear()
        def action(req,cancel):
            goal=NavigateToPose.Goal();goal.pose.header.frame_id='map'
            pose=c.departure_pose if req['skill_id']=='return_to_departure' else tuple(req['typed_parameters']['pose'])
            goal.pose.pose.position.x=pose[0];goal.pose.pose.position.y=pose[1];goal.pose.pose.orientation.w=1.
            handle=wait(self.client.send_goal_async(goal))
            if not handle.accepted:return result(req,outcome='failed',code='GOAL_REJECTED')
            future=handle.get_result_async()
            while not future.done():
                if cancel.is_set():wait(handle.cancel_goal_async());break
                time.sleep(.005)
            reply=wait(future)
            if reply.status!=GoalStatus.STATUS_SUCCEEDED:return result(req,outcome='failed',code='FAKE_NAV_FAILED')
            ev=stop_evidence(map_revision=c.map_revision)
            if req['skill_id']=='navigate_to':ev.update(terminal_state='SUCCEEDED',pose_achieved=True)
            else:ev['departure_pose_confirmed']=True
            # All wheel/pose facts here are fakes, not ROS hardware evidence.
            return result(req,evidence=ev,stopped=True,returned=req['skill_id']=='return_to_departure')
        handlers['navigate_to']=action;handlers['return_to_departure']=action
        return run_search(c,handlers,threading.Event(),policy=strict_policy())
    def test_fake_nav_success_and_return_failure(self):
        ok=self.invoke(False)
        self.assertEqual(ok['outcome'],'succeeded');self.assertEqual(self.server.goals,[1.,0.])
        failed=self.invoke(True)
        self.assertEqual(failed['outcome'],'failed');self.assertFalse(failed['returned'])
        self.assertIn('FAKE_NAV_FAILED',failed['reason'])
        self.assertEqual(len(self.node.get_publishers_info_by_topic('/cmd_vel')),0)


if __name__=='__main__':unittest.main()
