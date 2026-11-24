"""ROS discovery fixture in an isolated domain; publishes no messages."""
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from framework.readiness import velocity_input_issue


def names(node):return sorted(p.node_name for p in node.get_publishers_info_by_topic('/rosdemo_test/velocity_input'))
def wait(predicate):
 end=time.monotonic()+5
 while time.monotonic()<end:
  if predicate():return
  time.sleep(.05)
 raise TimeoutError('isolated graph discovery timed out')


def main():
 rclpy.init();probe=Node('isolated_velocity_probe');guard=Node('scan_cmd_vel_guard');remote=Node('rosdemo_pc_keyboard_teleop')
 guard_pub=guard.create_publisher(Twist,'/rosdemo_test/velocity_input',1)
 remote_pub=remote.create_publisher(Twist,'/rosdemo_test/velocity_input',1)
 try:
  wait(lambda:len(names(probe))==2)
  assert velocity_input_issue('find_bottle',names(probe),[]) is not None
  assert velocity_input_issue('map_room',names(probe),[]) is not None
  remote.destroy_node();remote=None
  wait(lambda:len(names(probe))==1)
  assert names(probe)==['scan_cmd_vel_guard']
  assert velocity_input_issue('find_bottle',names(probe),[]) is None
  assert not probe.get_publishers_info_by_topic('/cmd_vel')
  print('isolated graph: conflict rejected; no velocity message or /cmd_vel publisher')
 finally:
  if remote is not None:remote.destroy_node()
  guard.destroy_node();probe.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':main()
