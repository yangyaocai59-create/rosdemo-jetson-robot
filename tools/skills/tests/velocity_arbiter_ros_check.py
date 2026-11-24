"""Publish only an isolated test topic; never bridge to a real base."""
import os
import sys
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.velocity_arbiter_candidate import VelocityArbiterCandidate

assert os.environ.get('ROS_DOMAIN_ID')=='227' and os.environ.get('ROS_LOCALHOST_ONLY')=='1'


def main():
 rclpy.init();node=Node('isolated_arbiter_test');values=[]
 arbiter=VelocityArbiterCandidate(linear_limit=.15,angular_limit=.4)
 pub=node.create_publisher(Twist,'/rosdemo_test/arbiter_output',10)
 sub=node.create_subscription(Twist,'/rosdemo_test/arbiter_output',lambda m:values.append(m.linear.x),10)
 def tick():
  value=arbiter.tick();msg=Twist();msg.linear.x=value['linear'];msg.angular.z=value['angular'];pub.publish(msg)
 timer=node.create_timer(.05,tick)
 try:
  token=arbiter.grant('fake-task','navigation',1.,explicit_authorization=True)
  arbiter.update_gate(token,'fake-task',True);arbiter.submit(token,'navigation',1,.1,.2)
  end=time.monotonic()+.9
  while time.monotonic()<end:rclpy.spin_once(node,timeout_sec=.05)
  assert any(v>.09 for v in values),values
  assert len(values)>3 and values[-1]==0. and arbiter.state=='draining',values
  assert not node.get_publishers_info_by_topic('/cmd_vel')
  print('PASS: isolated command expiry latched zero; no /cmd_vel publisher')
 finally:
  node.destroy_timer(timer);node.destroy_subscription(sub);node.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':main()
