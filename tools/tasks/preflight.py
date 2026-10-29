#!/usr/bin/env python3
"""Bounded read-only readiness probe. Never publishes or calls services."""
import argparse,json,time
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from std_msgs.msg import String
from sensor_msgs.msg import LaserScan,JointState
from tf2_ros import Buffer,TransformListener
from rclpy.time import Time

def main():
 p=argparse.ArgumentParser();p.add_argument('--task',choices=['find_bottle','map_room','resume_search','return_home'],default='find_bottle');a=p.parse_args()
 rclpy.init(args=[]);n=Node('task_readiness_probe');seen={};buf=Buffer();listener=TransformListener(buf,n)
 def save(k,m):seen[k]=(time.monotonic(),m)
 qos=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
 subscriptions=[n.create_subscription(String,'/exploration/state',lambda m:save('state',m),qos),n.create_subscription(String,'/perception/objects',lambda m:save('camera',m),10),n.create_subscription(LaserScan,'/scan',lambda m:save('scan',m),qos_profile_sensor_data),n.create_subscription(JointState,'/joint_states',lambda m:save('wheels',m),qos_profile_sensor_data)]
 end=time.monotonic()+3
 while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.05)
 issues=[]
 def fresh(key,limit):return key in seen and time.monotonic()-seen[key][0]<limit
 if a.task=='map_room':
  names=set(n.get_node_names())
  if names.intersection({'rosdemo_base_driver','slam_toolbox','controller_server','exploration_session'}):issues.append('旧底盘/定位/导航仍运行：先正常停止旧栈，再新建地图')
 else:
  state={}
  try:state=json.loads(seen['state'][1].data)
  except (KeyError,ValueError):pass
  if not fresh('state',1.6):issues.append('定位导航栈未就绪：缺少新鲜安全门控状态，请先启动暂停状态的stack')
  if state.get('enabled'):issues.append('任务门控仍启用，请先暂停当前任务')
  if state.get('ready_error'):issues.append('安全门控：'+str(state['ready_error'])+'；不会自动清故障')
  if state and not(state.get('motion_output') and state.get('external_navigation')):issues.append('当前不是外部导航真实模式')
  if not fresh('scan',1):issues.append('雷达数据未更新：检查USB和雷达驱动')
  wheels=seen.get('wheels',(0,None))[1]
  if not fresh('wheels',.5) or len(wheels.velocity)!=4 or any(abs(v)>1e-6 for v in wheels.velocity):issues.append('未确认四轮静止：检查底盘反馈或等待停车')
  try:
   tf=buf.lookup_transform('map','base_footprint',Time());age=(n.get_clock().now().nanoseconds-Time.from_msg(tf.header.stamp).nanoseconds)/1e9
   if not -.1<=age<=.7:raise ValueError('stale')
  except Exception:issues.append('定位TF缺失或过期：先恢复定位并在RViz核对')
  if a.task!='return_home':
   try:
    d=json.loads(seen['camera'][1].data);age=(n.get_clock().now().nanoseconds-d['stamp_ns'])/1e9
    if not fresh('camera',1) or d.get('status')!='ok' or not 0<=age<1:raise ValueError('stale')
   except (KeyError,ValueError,TypeError):issues.append('相机识别未就绪：先启动vision；无需画面里已有瓶子')
 print(json.dumps({'ready':not issues,'issues':issues,'checked_unix_s':time.time(),'task':a.task,'motion_submitted':False},ensure_ascii=False))
 n.destroy_node();rclpy.shutdown()
if __name__=='__main__':main()
