#!/usr/bin/env python3
"""Bounded bottle search using existing independent exploration supervisor.
No Twist publisher. Explicit --allow-motion required; fresh map/pose required.
"""
import argparse,collections,hashlib,json,math,os,signal,subprocess,sys,time,fcntl
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import rclpy
from rclpy.action import ActionClient
from rclpy.time import Time
from rcl_interfaces.srv import GetParameters
from nav2_msgs.action import NavigateToPose
from std_msgs.msg import Bool,String
from sensor_msgs.msg import CameraInfo
from rclpy.qos import qos_profile_sensor_data
from exploration_monitor import Monitor
from tf2_ros import Buffer,TransformListener
from search_policy import repeated_bottle,valid_bottle,centering_angle,bottle_candidate,photo_validation_error
from object_position import camera_point,transform_point
from prepare_object_search import environment_only,prepare
from search_result import describe,render
from fixed_home import home_pose,require_at_home,require_in_doorway

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('--checkpoint',type=Path,required=True,help='Environment map checkpoint only; historical search plans are not accepted');p.add_argument('--home-config',type=Path,default=Path(__file__).with_name('fixed_search_home.json'));p.add_argument('--allow-motion',action='store_true');p.add_argument('--max-seconds',type=float,default=300);p.add_argument('--operation',choices=['search','resume_search','return_home'],default='search');p.add_argument('--recovery-result',type=Path);p.add_argument('--max-stations',type=int,default=22);a=p.parse_args()
 if not a.allow_motion:p.error('Explicit --allow-motion required')
 if not 150<=a.max_seconds<=600 or not 1<=a.max_stations<=22:p.error('Invalid finite test limits')
 search_lock=open(Path('/tmp')/f'rosdemo-object-search-{os.getuid()}.lock','w')
 try:fcntl.flock(search_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('另一份搜索任务正在运行')
 environment=environment_only(json.loads(a.checkpoint.read_text()))
 # Current supervisor uses map-axis bounds; refuse rotated anchors rather
 # than silently comparing a rotated rectangle to map coordinates.
 assert abs(environment['start_pose'][2])<1e-4 and math.hypot(*environment['start_pose'][:2])<1e-4,'Map-axis supervisor requires an origin-aligned rectangle'
 initial_map_hash=hashlib.sha256(Path(environment['map_prefix']+'.pgm').read_bytes()).hexdigest()
 home_config=json.loads(a.home_config.read_text())
 doorway=home_pose(home_config,environment['map_prefix'],initial_map_hash)
 doorway_radius=home_config['departure_radius_m'];home=None
 recovery=None
 if a.operation!='search':
  if not a.recovery_result:p.error('Recovery requires a previous result')
  recovery=json.loads(a.recovery_result.read_text())
  if recovery.get('map_prefix')!=environment['map_prefix'] or recovery.get('map_sha256')!=initial_map_hash:raise RuntimeError('Recovery map identity mismatch; use a new search from doorway')
  if recovery.get('stopped_verified') is not True:raise RuntimeError('Recovery requires previously verified stop')
  require_in_doorway(recovery['home'],doorway,doorway_radius)
 plan=None;actual_start=None;phase="setup";capture_warning=None
 a.output.mkdir(parents=True,exist_ok=False)
 last_stage=[None];last_status_write=[0.]
 def stage(state,message):
  last_stage[0]=(state,message);last_status_write[0]=time.monotonic()
  payload={'schema_version':1,'state':state,'message':message,'updated_unix_s':time.time()}
  tmp=a.output/'status.tmp';tmp.write_text(json.dumps(payload,ensure_ascii=False));tmp.replace(a.output/'status.json')
 stage('preparing','检查定位、相机及安全门控')
 rclpy.init(args=[]);n=Monitor(a.output/'events.jsonl');buf=Buffer();listener=TransformListener(buf,n)
 hb=n.create_publisher(Bool,'/central_patrol/heartbeat',10);timer=n.create_timer(.1,lambda:hb.publish(Bool(data=True)))
 observations=collections.deque(maxlen=30);camera_received=[0.]
 detection_not_before=[n.get_clock().now().nanoseconds]
 def detect(m):
  try:
   d=json.loads(m.data)
   if d.get('status')=='ok' and d.get('stamp_ns',0)>=detection_not_before[0] and 0<=n.get_clock().now().nanoseconds-d.get('stamp_ns',0)<1_000_000_000:
    camera_received[0]=time.monotonic();observations.append(d)
  except (ValueError,TypeError):pass
 sub=n.create_subscription(String,'/perception/objects',detect,10)
 camera_info=[]
 info_sub=n.create_subscription(CameraInfo,'/camera/d455/color/camera_info',lambda m:camera_info.append(m) or camera_info.__delitem__(slice(None,-1)),qos_profile_sensor_data)
 nav=ActionClient(n,NavigateToPose,'/navigate_to_pose');handle=None;active=False;begin=None;photo=None;error=None;child=None;returned=False;visited=[]
 def pose():
  t=buf.lookup_transform('map','base_footprint',Time());q=t.transform.rotation
  if not -100_000_000<=n.get_clock().now().nanoseconds-Time.from_msg(t.header.stamp).nanoseconds<=700_000_000:raise RuntimeError('Stale pose')
  return [t.transform.translation.x,t.transform.translation.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
 def guard():
  if last_stage[0] and time.monotonic()-last_status_write[0]>=5:stage(*last_stage[0])
  if not active:return
  states=n.rows.get('/exploration/state',[])
  if not states or time.time()-states[-1]['receive_wall_s']>1.6 or not n.state.get('enabled') or n.state.get('ready_error'):raise RuntimeError('Independent supervisor stopped: '+str(n.state))
  if time.monotonic()-begin>a.max_seconds-2:raise RuntimeError('Mission hard deadline')
  if a.operation!='return_home' and time.monotonic()-camera_received[0]>2:raise RuntimeError('Fresh camera detections lost')
 def spin(seconds):
  end=time.monotonic()+seconds
  while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.03);guard()
 def wait(f,seconds):
  end=time.monotonic()+seconds
  while not f.done():
   spin(.03)
   if time.monotonic()>end:raise RuntimeError('Action timed out')
  return f.result()
 def stopped():
  end=time.monotonic()+4;since=None
  while time.monotonic()<end:
   spin(.05);rows=n.rows.get('/joint_states',[])
   zero=bool(rows and time.time()-rows[-1]['receive_wall_s']<.5 and len(rows[-1]['velocity'])==4 and all(abs(v)<1e-6 for v in rows[-1]['velocity']))
   since=(since or time.monotonic()) if zero else None
   if since and time.monotonic()-since>.5:return
  raise RuntimeError('Four-wheel stop not verified')
 candidate_pause_until=0.
 def go(p,watch_candidates=False):
  nonlocal handle,candidate_pause_until
  guard();g=NavigateToPose.Goal();g.pose.header.frame_id='map';g.pose.header.stamp=n.get_clock().now().to_msg();g.pose.pose.position.x,g.pose.pose.position.y=map(float,p[:2]);g.pose.pose.orientation.z,g.pose.pose.orientation.w=math.sin(p[2]/2),math.cos(p[2]/2)
  stage('returning' if phase=='return' else 'searching','正在返航' if phase=='return' else '正在前往观察点')
  n.record('search_goal',{'pose':p});handle=wait(nav.send_goal_async(g),5)
  if not handle or not handle.accepted:raise RuntimeError('Goal rejected')
  result_future=handle.get_result_async();deadline=time.monotonic()+75
  while not result_future.done():
   spin(.03)
   if time.monotonic()>deadline:raise RuntimeError('Action timed out')
   if watch_candidates and time.monotonic()>=candidate_pause_until and observations:
    candidate=bottle_candidate(observations[-1],n.get_clock().now().nanoseconds)
    if candidate is not None and not result_future.done():
     stage('stopping_candidate','发现瓶子候选，正在取消导航并停车')
     n.record('moving_candidate_stop',{'candidate':candidate,'source_stamp_ns':observations[-1]['stamp_ns']})
     cancel=wait(handle.cancel_goal_async(),5)
     if cancel.return_code!=0 or not cancel.goals_canceling:raise RuntimeError('Candidate stop cancellation rejected')
     terminal=wait(result_future,5)
     if terminal.status not in (4,5):raise RuntimeError('Candidate stop failed: '+str(terminal.status))
     handle=None;stopped();candidate_pause_until=time.monotonic()+15
     return False
  result=result_future.result();handle=None
  if result.status!=4:raise RuntimeError('Navigation failed: '+str(result.status))
  stopped();current=pose()
  if math.dist(current[:2],p[:2])>.20 or abs(math.remainder(current[2]-p[2],2*math.pi))>.3:raise RuntimeError('Arrival pose outside tolerance')
  n.record('search_arrival',{'pose':current});return True
 def inspect():
  nonlocal child,photo,capture_warning
  stage('observing','停车观察瓶子候选')
  confirmed=False
  # Two stationary three-second windows; at most one bounded centering turn
  # between them. Use image bearing only, never invent a target distance.
  for attempt in range(2):
   observations.clear();until=time.monotonic()+3
   while time.monotonic()<until:spin(.05)
   now=n.get_clock().now().nanoseconds
   confirmed=repeated_bottle(list(observations),now)
   n.record('station_observation',{'pose':pose(),'confirmed_bottle':confirmed,
                                 'centering_attempt':attempt,'frames':list(observations)})
   fresh=[m for m in observations if bottle_candidate(m,now) is not None]
   if not fresh or not camera_info:
    confirmed=False;continue
   m=fresh[-1];ci=camera_info[-1];o=bottle_candidate(m,now)
   if ci.header.frame_id!=m['frame_id'] or abs(Time.from_msg(ci.header.stamp).nanoseconds-m['stamp_ns'])>1_000_000_000:
    confirmed=False;break
   box=o['box_xyxy'];pixel_error=(box[0]+box[2])/2-ci.k[2]
   if abs(pixel_error)<=.05*ci.width:
    if confirmed:break
    continue
   confirmed=False
   if attempt==1 or time.monotonic()-begin>a.max_seconds-120:break
   tc=buf.lookup_transform('base_link',m['frame_id'],Time(nanoseconds=m['stamp_ns']))
   ray=transform_point(camera_point(dict(o,depth_z_m=1.0),ci),tc.transform)
   ray-= [tc.transform.translation.x,tc.transform.translation.y,tc.transform.translation.z]
   angle=centering_angle(ray);current=pose()
   n.record('center_candidate',{'pixel_error':pixel_error,'yaw_delta_rad':angle,'confidence':o.get('confidence'),'bearing_only':True})
   go([current[0],current[1],current[2]+angle])
   stage('observing','居中后重新观察')
  if not confirmed:return False
  stage('capturing','目标已确认，保存照片及坐标')
  stopped();n.record('bottle_candidate',{'observations':list(observations)[-3:]})
  env=dict(os.environ,ROS_DOMAIN_ID='0',ROS_LOCALHOST_ONLY='0')
  with (a.output/'capture_stdout.json').open('w') as out,(a.output/'capture_stderr.log').open('w') as err:
   child=subprocess.Popen(['bash',str(Path(__file__).with_name('capture_object.sh')),'--target','bottle','--require-map-position','--require-search-bottle','--timeout','12'],env=env,stdout=out,stderr=err)
   end=time.monotonic()+18
   while child.poll() is None:
    spin(.05)
    if time.monotonic()>end:raise RuntimeError('Capture timeout')
   if child.returncode==2:
    result=json.loads((a.output/'capture_stdout.json').read_text())
    if result.get('reason')!='no_qualified_frame':raise RuntimeError('Capture failed; unexpected result')
    guard();pose();stopped()
    capture_warning='12秒内没有满足识别、深度和图像时刻TF要求的照片；目标未确认'
    n.record('capture_unconfirmed',{'reason':capture_warning})
    stage('returning','照片未确认，安全条件正常，准备返航')
    return True
   if child.returncode!=0:raise RuntimeError('Capture failed; see evidence')
  result=json.loads((a.output/'capture_stdout.json').read_text());meta=json.loads((Path(result['saved'])/'metadata.json').read_text())
  validation_error=photo_validation_error(meta)
  if validation_error:raise RuntimeError('Photo validation failed: '+validation_error)
  if time.time_ns()-meta['source_stamp_ns']>5_000_000_000:raise RuntimeError('Photo stale')
  photo=result;return True
 def interrupt(sig,frame):raise KeyboardInterrupt
 signal.signal(signal.SIGTERM,interrupt)
 try:
  assert nav.wait_for_server(timeout_sec=8),'Nav2 missing';spin(5)
  assert n.state.get('external_navigation') and n.state.get('motion_output') and not n.state.get('enabled'),n.state
  assert abs(n.state['max_run_s']-a.max_seconds)<.01,'Supervisor duration mismatch'
  assert not n.state.get('ready_error'),n.state
  assert n.summary()['publishers']['/cmd_vel']==['scan_cmd_vel_guard']
  assert sum(p.node_name=='rosdemo_base_driver' for p in n.get_subscriptions_info_by_topic('/cmd_vel'))==1,'Expected exactly one real chassis subscriber'
  assert n.state['patrol_bounds']==environment['rectangle'],'Supervisor/search bounds differ'
  assert sum(p.node_name=='exploration_session' for p in n.get_subscriptions_info_by_topic('/central_patrol/heartbeat'))==1
  assert not n.get_publishers_info_by_topic('/relocalization/cmd_vel_disabled')
  map_parameters=n.create_client(GetParameters,'/slam_toolbox/get_parameters')
  assert map_parameters.wait_for_service(timeout_sec=3),'SLAM map identity unavailable'
  loaded=wait(map_parameters.call_async(GetParameters.Request(names=['map_file_name','mode'])),3)
  assert len(loaded.values)==2 and loaded.values[0].type==4 and Path(loaded.values[0].string_value).resolve()==Path(environment['map_prefix']).resolve() and loaded.values[1].string_value=='localization','Loaded localization map does not match search environment'
  stopped();actual_start=pose()
  if recovery:home=list(recovery['home'])
  else:require_in_doorway(actual_start,doorway,doorway_radius);home=list(actual_start)
  # Generate a completely new route while motion is still paused. The only
  # position input is live robot TF, never the checkpoint's parked/target pose.
  plan=prepare(environment,{'robot_pose':actual_start,'return_pose':home})
  plan['return_pose']=home;plan['home_policy']='task_departure_within_doorway'
  if a.operation!='return_home':assert plan['stations'],'No safe search stations'
  assert plan['map_sha256']==initial_map_hash,'Map changed during preparation'
  (a.output/'fresh_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
  observations.clear();camera_received[0]=0.;detection_not_before[0]=n.get_clock().now().nanoseconds
  spin(3);stopped()
  assert not n.state.get('ready_error') and not n.state.get('enabled'),n.state
  current=pose()
  if not recovery:require_in_doorway(current,doorway,doorway_radius)
  assert math.dist(current[:2],actual_start[:2])<.10,'Robot moved during planning'
  if a.operation!='return_home' and time.monotonic()-camera_received[0]>1:raise RuntimeError('Camera not fresh')
  parameters=n.create_client(GetParameters,'/controller_server/get_parameters')
  assert parameters.wait_for_service(timeout_sec=3),'Controller parameter service missing'
  configured=wait(parameters.call_async(GetParameters.Request(names=['goal_checker.yaw_goal_tolerance'])),3)
  assert len(configured.values)==1 and configured.values[0].type==3 and 0<configured.values[0].double_value<=.04,'Load nav2_object_search.yaml for centering yaw tolerance'
  n.set_enabled(True);begin=time.monotonic();spin(1.2);active=True;guard()
  phase="search";found=True if a.operation=="return_home" else inspect()
  for station in plan['stations'][:a.max_stations]:
   if found or time.monotonic()-begin>a.max_seconds-170:break
   for yaw in station['view_yaws_rad']:
    if time.monotonic()-begin>a.max_seconds-170:break
    target=[station['x_m'],station['y_m'],yaw]
    arrived=go(target,watch_candidates=True)
    if inspect():found=True;break
    # Resume the interrupted waypoint once without another candidate stop;
    # this guarantees progress past a persistent false-positive patch.
    if not arrived:
     go(target)
     if inspect():found=True;break
    visited.append(target)
  phase="return"
  go(home);require_at_home(pose(),home);returned=True;n.set_enabled(False);active=False;stopped()
 except KeyboardInterrupt:error='Operator interrupted'
 except Exception as exc:error=repr(exc)
 finally:
  # Also cancel through the supervisor if an action acceptance timed out:
  # a pending server goal may exist even without a local handle.
  active=False
  try:n.set_enabled(False)
  except Exception as exc:n.record('pause_error',{'error':repr(exc)})
  if handle:
   try:rclpy.spin_until_future_complete(n,handle.cancel_goal_async(),timeout_sec=2)
   except Exception:pass
  if child and child.poll() is None:child.terminate();child.wait(timeout=3)
  timer.cancel();hb.publish(Bool(data=False));spin(2)
  rows=n.rows.get('/joint_states',[]);zero=bool(rows and time.time()-rows[-1]['receive_wall_s']<.5 and len(rows[-1]['velocity'])==4 and all(abs(v)<1e-6 for v in rows[-1]['velocity']))
  report={'operation':a.operation,'map_prefix':environment['map_prefix'],'map_sha256':initial_map_hash,'capture_warning':capture_warning,'recovery_source':str(a.recovery_result) if recovery else None,'phase':phase,'error':error,'home':home,'actual_start':actual_start,'home_policy':'task_departure_within_doorway','returned':returned,'photo':photo,'visited':visited,'stopped_verified':zero,'complete_search_coverage':False,'velocity_publisher_created':False,'history_policy':'fresh_search_environment_only','history_loaded':False}
  report['outcome']=describe(report)
  stage('finished',report['outcome']['message'])
  (a.output/'SUMMARY.txt').write_text(render(report,a.output)+'\n')
  (a.output/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True);print(render(report,a.output),flush=True)
  n.file.close();nav.destroy();n.destroy_node();rclpy.try_shutdown()
 if error:raise SystemExit(1)
if __name__=='__main__':main()
