"""Isolated Nav2 cancel/terminal race, with no real navigation or velocity."""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'camera'))
import rclpy
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient,ActionServer,CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from search_cleanup import cancel_navigation
from nav_cancel_identity import cancellation_acknowledged


def spin_wait(future,timeout_sec=5):
 end=time.monotonic()+timeout_sec
 while not future.done() and time.monotonic()<end:time.sleep(.005)


class FakeNav(Node):
 def __init__(self):
  super().__init__('isolated_cancel_nav')
  self.started=threading.Event();self.cancel_seen=threading.Event();self.allow_finish=threading.Event()
  self.server=ActionServer(self,NavigateToPose,'/rosdemo_test/cancel_nav',execute_callback=self.execute,
                           cancel_callback=lambda _:CancelResponse.ACCEPT,callback_group=ReentrantCallbackGroup())
 def execute(self,goal):
  self.started.set()
  end=time.monotonic()+8
  while not goal.is_cancel_requested and time.monotonic()<end:time.sleep(.01)
  if not goal.is_cancel_requested:goal.abort();return NavigateToPose.Result()
  self.cancel_seen.set()
  if self.allow_finish.wait(3):goal.canceled()
  else:goal.abort()
  return NavigateToPose.Result()


class CancelTest(unittest.TestCase):
 def test_ros_cancel_receipt_matches_actual_client_goal_uuid(self):
  rclpy.init();server=FakeNav();client_node=Node('isolated_identity_client')
  client=ActionClient(client_node,NavigateToPose,'/rosdemo_test/cancel_nav')
  executor=MultiThreadedExecutor(num_threads=4);executor.add_node(server);executor.add_node(client_node)
  thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
  handle=None
  try:
   self.assertTrue(client.wait_for_server(timeout_sec=5))
   submission=client.send_goal_async(NavigateToPose.Goal());spin_wait(submission)
   handle=submission.result();self.assertTrue(handle.accepted);self.assertTrue(server.started.wait(2))
   reply=handle.cancel_goal_async();spin_wait(reply)
   self.assertTrue(reply.done())
   receipt=reply.result()
   self.assertTrue(cancellation_acknowledged(receipt,handle.goal_id),
       f'code={receipt.return_code!r}/{type(receipt.return_code).__name__}; owned_type={type(handle.goal_id.uuid).__name__}; '
       f'owned_item={type(handle.goal_id.uuid[0]).__name__}; count={len(receipt.goals_canceling)}; '
       f'receipt_item={type(receipt.goals_canceling[0].goal_id.uuid[0]).__name__ if receipt.goals_canceling else "none"}')
   self.assertTrue(server.cancel_seen.wait(2));server.allow_finish.set()
   terminal=handle.get_result_async();spin_wait(terminal)
   self.assertTrue(terminal.done());self.assertEqual(terminal.result().status,5)
   self.assertFalse(client_node.get_publishers_info_by_topic('/cmd_vel'))
  finally:
   server.allow_finish.set()
   if handle is not None:
    try:spin_wait(handle.get_result_async(),timeout_sec=3)
    except Exception:pass
   executor.shutdown(timeout_sec=5);thread.join(5)
   client_node.destroy_node();server.destroy_node();rclpy.try_shutdown()

 def test_cancel_acceptance_does_not_finish_until_terminal(self):
  rclpy.init();server=FakeNav();client_node=Node('isolated_cancel_client')
  client=ActionClient(client_node,NavigateToPose,'/rosdemo_test/cancel_nav')
  executor=MultiThreadedExecutor(num_threads=4);executor.add_node(server);executor.add_node(client_node)
  thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
  worker=None
  try:
   self.assertTrue(client.wait_for_server(timeout_sec=5))
   future=client.send_goal_async(NavigateToPose.Goal());spin_wait(future)
   handle=future.result();self.assertTrue(handle.accepted);self.assertTrue(server.started.wait(2))
   values=[];errors=[]
   def cancel():
    try:values.append(cancel_navigation(handle,spin_wait))
    except Exception as exc:errors.append(exc)
   worker=threading.Thread(target=cancel,daemon=True);worker.start()
   self.assertTrue(server.cancel_seen.wait(2));time.sleep(.08)
   self.assertTrue(worker.is_alive());self.assertEqual(values,[])
   server.allow_finish.set();worker.join(3)
   self.assertFalse(worker.is_alive());self.assertEqual(errors,[]);self.assertEqual(values,[5])
   self.assertFalse(client_node.get_publishers_info_by_topic('/cmd_vel'))
  finally:
   server.allow_finish.set()
   if worker:worker.join(4)
   executor.shutdown(timeout_sec=5);thread.join(5)
   client_node.destroy_node();server.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':unittest.main()
