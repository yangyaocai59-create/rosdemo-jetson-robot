#!/usr/bin/env python3
"""Bounded read-only readiness probe; only service call reads map parameters."""
import argparse,json,time,hashlib
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from std_msgs.msg import String
from sensor_msgs.msg import LaserScan,JointState,BatteryState
from diagnostic_msgs.msg import DiagnosticArray
from pathlib import Path
import sys,math
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.system_status import collect
from framework.stream_timing import StreamTiming
from framework.tf_policy import max_age as max_tf_age
from framework.readiness import mapping_conflicts,velocity_input_issue_with_discovery
from framework.readiness_diagnostics import receipt_snapshot
from framework.map_bundle import snapshot_with_spin,MapBundleError
from framework.localization_session import LocalizationSessionGuard,LocalizationSessionError
from tf2_ros import Buffer,TransformListener
from rcl_interfaces.srv import GetParameters
from rclpy.time import Time

def main():
 p=argparse.ArgumentParser();p.add_argument('--task',choices=['find_bottle','find_object','map_room','resume_search','return_home','transition','stack_startup','vision_startup','stack_post_vision'],default='find_bottle');a=p.parse_args()
 if a.task=='stack_post_vision':
  from runtime.post_vision_probe import observe
  print(json.dumps(observe(),ensure_ascii=False));return
 if a.task in ('stack_startup','vision_startup'):
  from runtime.startup_probe import observe
  print(json.dumps(observe(a.task),ensure_ascii=False));return
 rclpy.init(args=[]);n=Node('task_readiness_probe');seen={};buf=Buffer();listener=TransformListener(buf,n);timing=StreamTiming()
 def save(k,m):
  received=time.monotonic();seen[k]=(received,m);source=None
  if hasattr(m,'header'):source=m.header.stamp.sec*1000000000+m.header.stamp.nanosec
  elif k=='camera':
   try:
    data=json.loads(m.data)
    if isinstance(data,dict):source=data.get('stamp_ns')
   except (ValueError,TypeError):pass
  timing.observe(k,received,n.get_clock().now().nanoseconds,source)
 qos=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
 subscriptions=[n.create_subscription(String,'/exploration/state',lambda m:save('state',m),qos),n.create_subscription(String,'/perception/objects',lambda m:save('camera',m),10),n.create_subscription(String,'/perception/health',lambda m:save('vision_health',m),1),n.create_subscription(LaserScan,'/scan',lambda m:save('scan',m),qos_profile_sensor_data),n.create_subscription(JointState,'/joint_states',lambda m:save('wheels',m),qos_profile_sensor_data)]
 subscriptions.append(n.create_subscription(BatteryState,'/battery_state',lambda m:save('battery',m),qos_profile_sensor_data))
 def save_motor_bus(message):
  for item in message.status:
   if item.name=='rosdemo_base/motor_bus':
    seen['motor_bus']=(time.monotonic(),{'received_unix_s':time.time(),'values':{x.key:x.value for x in item.values}})
 subscriptions.append(n.create_subscription(DiagnosticArray,'/diagnostics',save_motor_bus,10))
 end=time.monotonic()+3
 while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.05)
 issues=[];pose_info=None;tf_diagnostic=None
 loaded_map=None
 if a.task not in ('map_room','transition'):
  session=LocalizationSessionGuard(n.get_publishers_info_by_topic)
  try:
   session.bind()
   client=n.create_client(GetParameters,'/slam_toolbox/get_parameters')
   if not client.wait_for_service(timeout_sec=.5):raise ValueError('地图参数服务不可用')
   future=client.call_async(GetParameters.Request(names=['map_file_name','mode']))
   rclpy.spin_until_future_complete(n,future,timeout_sec=1)
   values=future.result().values
   if len(values)!=2 or any(v.type!=4 for v in values):raise ValueError('地图参数类型无效')
   prefix=values[0].string_value;mode=values[1].string_value;path=Path(prefix+'.pgm')
   if mode!='localization':raise ValueError('SLAM不是定位模式')
   if not prefix or not path.is_file():raise ValueError('地图文件不可用')
   bundle=snapshot_with_spin(str(Path(prefix).resolve()),lambda seconds:rclpy.spin_once(n,timeout_sec=seconds))
   digest=bundle['files']['.pgm']['sha256']
   session.check(force=True)
   loaded_map={'prefix':str(Path(prefix).resolve()),'mode':mode,'sha256':digest,'disk_bundle':bundle,'publisher_session':session.report()}
  except (MapBundleError,LocalizationSessionError,AttributeError,IndexError,OSError,ValueError,TypeError):
   loaded_map=None
   issues.append('地图或定位发布端身份未确认；请等待定位稳定后重新检查，不沿用旧就绪结果')

 conflict=velocity_input_issue_with_discovery(a.task,
  lambda:(n.get_publishers_info_by_topic('/cmd_vel'),n.get_publishers_info_by_topic('/relocalization/cmd_vel_disabled')),
  lambda wait:rclpy.spin_once(n,timeout_sec=wait))
 # Snapshot at evaluation, rather than after subsequent service calls.
 receipt_at_gate=receipt_snapshot(seen,time.monotonic())
 def fresh(key,limit):return key in seen and time.monotonic()-seen[key][0]<limit
 if a.task=='map_room':
  names=set(n.get_node_names())
  issues.extend(mapping_conflicts(names))
 else:
  state={}
  try:
   state=json.loads(seen['state'][1].data)
   if not isinstance(state,dict):raise ValueError('状态不是对象')
  except (KeyError,ValueError):state={}
  if fresh('state',1.6) and not state:issues.append('安全门控状态格式无效')
  if not fresh('state',1.6):issues.append('定位导航栈未就绪：缺少新鲜安全门控状态，请先启动暂停状态的stack')
  if state.get('enabled'):issues.append('任务门控仍启用，请先暂停当前任务')
  if a.task!='transition' and state.get('ready_error'):issues.append('安全门控：'+str(state['ready_error'])+'；不会自动清故障')
  if state and not(state.get('motion_output') and state.get('external_navigation')):issues.append('当前不是外部导航真实模式')
  if a.task!='transition' and not fresh('scan',1):issues.append('雷达数据未更新：检查USB和雷达驱动')
  wheels=seen.get('wheels',(0,None))[1]
  if not fresh('wheels',.5) or len(wheels.velocity)!=4 or any(not math.isfinite(v) or abs(v)>1e-6 for v in wheels.velocity):issues.append('未确认四轮静止：检查底盘反馈或等待停车')
  try:
   tf=buf.lookup_transform('map','base_footprint',Time());age=(n.get_clock().now().nanoseconds-Time.from_msg(tf.header.stamp).nanoseconds)/1e9
   if not -.1<=age<=max_tf_age(state):raise ValueError('stale')
   translation=tf.transform.translation;rotation=tf.transform.rotation
   if not all(math.isfinite(v) for v in (translation.x,translation.y,translation.z,rotation.x,rotation.y,rotation.z,rotation.w)):raise ValueError('TF包含非有限数值')
   q=tf.transform.rotation;pose_info={'frame':'map','x':tf.transform.translation.x,'y':tf.transform.translation.y,'yaw':math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z)),'source_age_s':age,'observed_unix_s':time.time()}
  except Exception as exc:
   tf_diagnostic={'exception_type':type(exc).__name__,'detail':str(exc)}
   if a.task!='transition':issues.append('定位TF缺失或过期：先恢复定位并在RViz核对')
  if a.task not in ('return_home','transition'):
   try:
    d=json.loads(seen['camera'][1].data);age=(n.get_clock().now().nanoseconds-d['stamp_ns'])/1e9
    if not fresh('camera',1) or d.get('status')!='ok' or not 0<=age<1:raise ValueError('stale')
   except (KeyError,ValueError,TypeError,AttributeError):issues.append('相机识别未就绪：先启动vision；无需画面里已有瓶子')
 if conflict:issues.append(conflict)

 resources=collect()
 if not resources['disk_ready'] and a.task!='transition':issues.extend(resources['warnings'][:1])
 battery={'status':'unavailable','thresholds_verified':False}
 if fresh('battery',2):
  b=seen['battery'][1];battery={'status':'fresh','voltage':float(b.voltage) if math.isfinite(b.voltage) else None,'thresholds_verified':False,'state_of_charge_trusted':False}
 # Keep all diagnostic ages anchored to the same sampling point as
 # checked_unix_s, rather than labelling earlier samples with a later time.
 sample_mono=time.monotonic();sample_ros_ns=n.get_clock().now().nanoseconds;sample_unix_s=time.time()
 telemetry=timing.summary(sample_mono,sample_ros_ns)
 vision_health=None
 try:
  v=json.loads(seen['vision_health'][1].data)
  if isinstance(v,dict) and v.get('schema_version')==1 and isinstance(v.get('streams'),dict):
   stamp=v.get('stamp_ns')
   source_age_s=(sample_ros_ns-stamp)/1e9 if isinstance(stamp,int) and not isinstance(stamp,bool) and 0<stamp<2**63 else None
   vision_health={'receive_age_s':sample_mono-seen['vision_health'][0],
                  'source_age_s':source_age_s,
                  'diagnosis_messages':[str(x)[:200] for x in v.get('diagnosis_messages',[])[:10]],
                  'streams':{k:v['streams'].get(k,{}) for k in ('color','depth','result')}}
 except (KeyError,TypeError,ValueError):pass
 motor_bus=seen.get('motor_bus',(0,None))[1] if fresh('motor_bus',2) else None
 print(json.dumps({'loaded_map':loaded_map,'pose':pose_info,'tf_diagnostic':tf_diagnostic,'receipt_at_gate':receipt_at_gate,'telemetry':telemetry,'vision_health':vision_health,'battery':battery,'motor_bus':motor_bus,'resources':resources,'ready':not issues,'issues':issues,'checked_unix_s':sample_unix_s,'task':a.task,'motion_submitted':False},ensure_ascii=False))
 n.destroy_node();rclpy.shutdown()
if __name__=='__main__':main()
