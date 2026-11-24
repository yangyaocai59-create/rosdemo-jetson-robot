#!/usr/bin/env python3
"""One actual RoomMapper stop with delayed fake Nav2; isolated ROS only."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import rclpy
from rclpy.action import ActionServer,CancelResponse,GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import QoSProfile,DurabilityPolicy
from nav2_msgs.action import NavigateToPose
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from std_srvs.srv import SetBool

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper

assert os.environ.get('ROS_DOMAIN_ID')=='228' and os.environ.get('ROS_LOCALHOST_ONLY')=='1'


class Fixture(Node):
 def __init__(self):
  super().__init__('fake_mapping_handoff');self.enabled=True;self.goal_cancelled=threading.Event();self.cancel_seen=threading.Event();self.release_result=threading.Event()
  self.state=self.create_publisher(String,'/exploration/state',QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
  self.wheels=self.create_publisher(JointState,'/joint_states',10)
  self.service=self.create_service(SetBool,'/exploration/set_enabled',self.pause)
  self.server=ActionServer(self,NavigateToPose,'/navigate_to_pose',self.execute,
    goal_callback=self.accept,cancel_callback=lambda _:CancelResponse.ACCEPT,callback_group=ReentrantCallbackGroup())
  self.timer=self.create_timer(.05,self.publish_samples)
 def pause(self,request,response):
  self.enabled=request.data;response.success=True;return response
 def accept(self,_):
  time.sleep(.35);return GoalResponse.ACCEPT
 def execute(self,goal):
  end=time.monotonic()+5
  while not goal.is_cancel_requested and time.monotonic()<end:time.sleep(.01)
  if goal.is_cancel_requested:
   self.cancel_seen.set()
   if self.release_result.wait(4):goal.canceled();self.goal_cancelled.set()
   else:goal.abort()
  else:goal.abort()
  return NavigateToPose.Result()
 def publish_samples(self):
  self.state.publish(String(data='{"enabled":'+('true' if self.enabled else 'false')+'}'))
  msg=JointState();msg.header.stamp=self.get_clock().now().to_msg();msg.velocity=[0.]*4;self.wheels.publish(msg)


def main():
 rclpy.init();executor=MultiThreadedExecutor(num_threads=4);fixture=Fixture();executor.add_node(fixture)
 thread=threading.Thread(target=executor.spin,daemon=True);thread.start();mapper=None
 try:
  with tempfile.TemporaryDirectory(prefix='mapping-handoff-test-') as folder:
   folder=Path(folder);config=Path(__file__).resolve().parents[1]/'config/room.yaml'
   (folder/'room.yaml').write_text(config.read_text());(folder/'session.json').write_text('{"autostart": false}');mapper=RoomMapper(folder)
   assert mapper.enable.wait_for_service(timeout_sec=4)
   assert mapper.navigator.wait_for_server(timeout_sec=4)
   saved=threading.Event();snapshot=[]
   def fake_save():
    snapshot.append(mapper.stop_handoff.poll(time.monotonic(),mapper.supervisor,mapper.super_received))
    mapper.phase='PAUSED';saved.set()
   mapper.begin_save=fake_save
   mapper.phase='NAVIGATING'
   future=mapper.navigator.send_goal_async(NavigateToPose.Goal())
   mapper.pending=('nav_send',future,time.monotonic()+8)
   mapper.stop('isolated_fixture','PARTIAL')
   executor.add_node(mapper)
   assert fixture.cancel_seen.wait(4),'fake goal was not cancelled'
   time.sleep(1.3)
   assert not saved.is_set(),'cancel acceptance was incorrectly treated as goal terminal'
   fixture.release_result.set()
   assert saved.wait(8),'mapping stop did not complete'
   assert fixture.goal_cancelled.is_set() and snapshot[-1]['verified'],snapshot
   assert not mapper.get_publishers_info_by_topic('/cmd_vel')
   print('PASS: late goal terminal, supervisor pause and continuous wheel feedback; no /cmd_vel publisher')
 finally:
  fixture.release_result.set()
  if mapper is not None:
   executor.remove_node(mapper);mapper.planner.destroy();mapper.navigator.destroy();mapper.listener.unregister()
   mapper.pool.shutdown(wait=True);mapper.log.close();mapper.destroy_node()
  executor.shutdown(timeout_sec=5);thread.join(5);fixture.server.destroy();fixture.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':main()
