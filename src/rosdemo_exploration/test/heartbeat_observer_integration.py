#!/usr/bin/python3
"""Recording heartbeat traffic must not be counted as an additional supervisor."""
from pathlib import Path
import sys,time,json
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'tools'))
from bounded_waypoint_trial import heartbeat_supervisor_count
import rclpy
from rclpy.executors import SingleThreadedExecutor
from std_msgs.msg import Bool
rclpy.init(args=[]);supervisor=rclpy.create_node('exploration_session');recorder=rclpy.create_node('read_only_recorder_fixture');probe=rclpy.create_node('heartbeat_subscription_check');s=supervisor.create_subscription(Bool,'/central_patrol/heartbeat',lambda m:None,10);r=recorder.create_subscription(Bool,'/central_patrol/heartbeat',lambda m:None,10);p=probe.create_publisher(Bool,'/central_patrol/heartbeat',10);ex=SingleThreadedExecutor()
for n in [supervisor,recorder,probe]:ex.add_node(n)
end=time.monotonic()+4
while time.monotonic()<end and p.get_subscription_count()<2:ex.spin_once(timeout_sec=.05)
assert p.get_subscription_count()==2;assert heartbeat_supervisor_count(probe)==1;assert not probe.get_publishers_info_by_topic('/cmd_vel');print(json.dumps({'passed':True,'all_heartbeat_subscribers':2,'supervisors':heartbeat_supervisor_count(probe),'velocity_publishers':0}))
for n in [supervisor,recorder,probe]:ex.remove_node(n);n.destroy_node()
ex.shutdown();rclpy.shutdown()
