#!/usr/bin/env python3
"""Bounded bottle search using existing independent exploration supervisor.
No Twist publisher. Explicit --allow-motion required; fresh map/pose required.
"""
import argparse,collections,hashlib,json,math,os,signal,subprocess,sys,time,fcntl,uuid
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import rclpy
from rclpy.action import ActionClient
from rclpy.time import Time
from rcl_interfaces.srv import GetParameters
from nav2_msgs.action import NavigateToPose
from std_msgs.msg import Bool,String
from unique_identifier_msgs.msg import UUID
from sensor_msgs.msg import CameraInfo,Image
from rclpy.qos import qos_profile_sensor_data,QoSProfile,ReliabilityPolicy
from exploration_monitor import Monitor
from tf2_ros import Buffer,TransformListener
from search_policy import repeated_object,valid_object,centering_angle,object_candidate,photo_validation_error,latest_frame,append_live_detection,detection_frame_valid
from framework.policy import POLICY,target_name,effective_search_policy
from framework.observation import ViewLedger
from framework.evidence import fingerprint
from framework.executor_status import progress
from framework.live_telemetry import capture as capture_live_telemetry
from framework.errors import TaskError,capture_error,supervisor_error,require
from framework.result_contract import normalize as normalize_result,bind_task_id
from framework.fault_attribution import nearby_base_fault
from framework.tf_policy import max_age as max_tf_age
from framework.map_bundle import snapshot as snapshot_map_bundle,snapshot_with_spin,verify_recovery_bundle,MapBundleError
from framework.localization_session import LocalizationSessionGuard,LocalizationSessionError,parse_start_context,verify_start_context
from capture_validation import require_photo
from search_cleanup import cleanup,terminate_capture,cancel_navigation,resolve_pending_navigation,wheel_stop_evidence,supervisor_pause_evidence
from observation_decision import decide as decide_observation,empty_view_sufficient
from candidate_continuity import CandidateContinuity
from skills.search_adapter import make_search_skills
from skills.visual_evidence import VisualEvidenceSkill
from skills.search_mission import SearchMission
from skills.synchronous_contracts import SynchronousSearchContracts
from framework.authority_protocol import digest as contract_digest,AuthorityError
from framework.execution_health import ExecutionHealthSender
from skills.navigation_transport import NavigationTransport
from observation_diagnostics import summarize_window
from object_position import camera_point,transform_point,validate_evidence_inputs,position_error_reason
from prepare_object_search import environment_only,prepare_with_spin
from search_result import describe,render
from fixed_home import home_pose,require_at_home,require_in_doorway
from two_frame_confirmation import TwoFrameConfirmer,_envelope_valid
from nav_cancel_identity import cancellation_acknowledged,navigation_terminal,_goal_bytes
from return_map_identity import MapIdentityError,verify_slam_parameters
from search_evidence_buffer import EvidenceBuffer
from search_evidence_process import EvidenceWriteJob

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('--checkpoint',type=Path,required=True,help='Environment map checkpoint only; historical search plans are not accepted');p.add_argument('--home-config',type=Path,default=Path(__file__).with_name('fixed_search_home.json'));p.add_argument('--allow-motion',action='store_true');p.add_argument('--max-seconds',type=float,default=POLICY['search']['max_seconds']);p.add_argument('--target',choices=list(POLICY['search']['supported_targets']),default=POLICY['search']['default_target']);p.add_argument('--operation',choices=['search','resume_search','return_home'],default='search');p.add_argument('--recovery-result',type=Path);p.add_argument('--max-stations',type=int,default=22);a=p.parse_args()
 adapter_mode=os.environ.get('ROSDEMO_SEARCH_SKILLS_ADAPTER','delegate')
 if adapter_mode not in ('delegate','legacy'):p.error('ROSDEMO_SEARCH_SKILLS_ADAPTER must be delegate or legacy')
 label=target_name(a.target);search_policy=POLICY['search'];ledger=ViewLedger()
 effective_policy=effective_search_policy()
 visual_mode=effective_policy.mode=='two_frame_class'
 # Local wrappers preserve candidate/confirmation separation for all supported classes.
 def bottle_candidate(message,now):return object_candidate(message,now,a.target)
 def repeated_bottle(messages,now):return repeated_object(messages,now,a.target)
 if not a.allow_motion:p.error('Explicit --allow-motion required')
 print('Effective search policy: '+json.dumps(asdict(effective_policy),ensure_ascii=False,sort_keys=True),flush=True)
 if not 150<=a.max_seconds<=600 or not 1<=a.max_stations<=22:p.error('Invalid finite test limits')
 a.max_stations=min(a.max_stations,search_policy['max_stations'])
 if a.max_seconds>search_policy['max_seconds']:raise RuntimeError('Requested duration exceeds shared policy')
 search_lock=open(Path('/tmp')/f'rosdemo-object-search-{os.getuid()}.lock','w')
 try:fcntl.flock(search_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('另一份搜索任务正在运行')
 environment=environment_only(json.loads(a.checkpoint.read_text()))
 # Current supervisor uses map-axis bounds; refuse rotated anchors rather
 # than silently comparing a rotated rectangle to map coordinates.
 require(abs(environment['start_pose'][2])<1e-4 and math.hypot(*environment['start_pose'][:2])<1e-4,'MAP_FRAME_UNSUPPORTED','Map-axis supervisor requires an origin-aligned rectangle',code='LOCALIZATION_OR_MAP',module='localization')
 initial_map_bundle=snapshot_map_bundle(environment['map_prefix'])
 initial_map_hash=initial_map_bundle['files']['.pgm']['sha256']
 home_config=json.loads(a.home_config.read_text())
 doorway=home_pose(home_config,environment['map_prefix'],initial_map_hash)
 doorway_radius=home_config['departure_radius_m'];home=None
 recovery=None
 if a.operation!='search':
  if not a.recovery_result:p.error('Recovery requires a previous result')
  recovery=json.loads(a.recovery_result.read_text())
  verify_recovery_bundle(recovery,prefix=environment['map_prefix'],expected_digest=initial_map_bundle['digest'])
  if recovery.get('map_prefix')!=environment['map_prefix'] or recovery.get('map_sha256')!=initial_map_hash:raise RuntimeError('Recovery map identity mismatch; use a new search from doorway')
  if recovery.get('stopped_verified') is not True:raise RuntimeError('Recovery requires previously verified stop')
  require_in_doorway(recovery['home'],doorway,doorway_radius)
  if a.operation=='resume_search' and recovery.get('target','bottle')!=a.target:raise RuntimeError('Recovery target mismatch')
 plan=None;mission=None;skill_contracts=None;expected_localization_context=None;actual_start=None;phase="setup";capture_warning=None;error_detail=None;observation_diagnostics=[];navigation_failure=None
 health_sender=None;health_last=[None,0.];health_waiting=[False];health_arming=[False];health_finalizing=[False]
 if 'ROSDEMO_EXECUTOR_HEALTH_FD' in os.environ:
  health_sender=ExecutionHealthSender.from_fd(int(os.environ['ROSDEMO_EXECUTOR_HEALTH_FD']),expected_task_id=os.environ.get('ROSDEMO_TASK_ID'))
 def report_execution_health(value,ready):
  if health_sender is None:return
  now=time.monotonic()
  navigation=nav.control_observation() if health_sender.bootstrap['schema_version']==2 else None
  health_key=(value,ready,navigation)
  if health_last[0]!=health_key or now-health_last[1]>=.05:
   try:health_sender.report(value,ready=ready,navigation=navigation)
   except OSError as exc:raise TaskError('SAFETY_GATE','EXECUTION_HEALTH_CHANNEL_LOST','Execution health link unavailable','control') from exc
   health_last[:]=[health_key,now]
 a.output.mkdir(parents=True,exist_ok=False)
 (a.output/'configuration.json').write_text(json.dumps(fingerprint(),ensure_ascii=False,indent=2))
 last_stage=[None];last_status_write=[0.];monitor_ref=[None];camera_received=[0.];confirmer_ref=[None]
 def stage(state,message):
  last_stage[0]=(state,message);last_status_write[0]=time.monotonic()
  payload=progress(state,message,'object_search',os.environ.get('ROSDEMO_TASK_ID'))
  if confirmer_ref[0] is not None and visual_mode:
   payload['recognition']={'candidate_frames':confirmer_ref[0].candidate_count,'reason':confirmer_ref[0].last_reason}
  monitor=monitor_ref[0]
  if monitor is not None:
   row=next((x for x in reversed(monitor.rows.get('/diagnostics',[])) if x.get('name')=='rosdemo_base/motor_bus'),None)
   if row:payload['motor_bus']={'received_unix_s':row.get('receive_wall_s'),'values':row.get('values')}
   payload['live_telemetry']=capture_live_telemetry(os.environ.get('ROSDEMO_TASK_ID'),monitor.rows,time.monotonic()-monitor.begin,payload['updated_unix_s'],camera_received[0]-monitor.begin if camera_received[0] else None)
  tmp=a.output/'status.tmp';tmp.write_text(json.dumps(payload,ensure_ascii=False));tmp.replace(a.output/'status.json')
 stage('preparing','检查定位、相机及安全门控')
 # Dynamic TF is high-rate and must remain fresh. Static TF retains the
 # listener's transient-local reliable default; stale/future age gates below
 # remain authoritative if a best-effort dynamic update is lost.
 rclpy.init(args=[]);n=Monitor(a.output/'events.jsonl',max_history=2000);monitor_ref[0]=n;buf=Buffer();listener=TransformListener(buf,n,qos=qos_profile_sensor_data)
 localization_session=LocalizationSessionGuard(n.get_publishers_info_by_topic)
 hb=n.create_publisher(Bool,'/central_patrol/heartbeat',10);timer=n.create_timer(.1,lambda:hb.publish(Bool(data=True)))
 observations=collections.deque(maxlen=30);recognition_reasons=collections.Counter()
 detection_not_before=[n.get_clock().now().nanoseconds]
 confirmation=[None];evidence_cache=EvidenceBuffer();recognition=search_policy['recognition']
 confirmer=TwoFrameConfirmer(a.target,min_confidence=effective_policy.confirmation_confidence,confirmation_window_s=effective_policy.confirmation_window_s,max_frame_age_s=effective_policy.max_frame_age_s)
 confirmer_ref[0]=confirmer
 confirmer.reset(os.environ.get('ROSDEMO_TASK_ID') or a.output.name,detection_not_before[0])
 def detect(m):
  try:
   d=json.loads(m.data)
   valid=_envelope_valid(d) if visual_mode else detection_frame_valid(d)
   if not valid:
    detection_not_before[0]=n.get_clock().now().nanoseconds
    confirmer.clear_pending('STREAM_INVALID');recognition_reasons['STREAM_INVALID']+=1
    observations.clear()
    return
   now_ns=n.get_clock().now().nanoseconds
   fresh=0<=now_ns-d['stamp_ns']<1_000_000_000 and d['stamp_ns']>=detection_not_before[0]
   if not fresh:recognition_reasons['FRAME_STALE']+=1
   if not fresh and visual_mode and active and phase=='search' and confirmation[0] is None:
    # Still observe the clock on rejected messages: otherwise a ROS-time
    # rollback can be hidden until the clock catches up, joining two epochs.
    confirmer.update(d,now_ns)
    if confirmer.last_reason:recognition_reasons[confirmer.last_reason]+=1
   if fresh and (visual_mode or append_live_detection(observations,d,now_ns,detection_not_before[0])):
    if visual_mode:observations.append(d)
    camera_received[0]=time.monotonic()
    if visual_mode and active and phase=='search' and confirmation[0] is None:
     before=confirmer.candidate_count
     result=confirmer.update(d,now_ns)
     if confirmer.last_reason:recognition_reasons[confirmer.last_reason]+=1
     if result is not None:
      confirmation[0]=result
      evidence_cache.pin([result.first_stamp_ns,result.second_stamp_ns],expected={
       result.first_stamp_ns:result.first_frame,result.second_stamp_ns:result.second_frame})
      n.record('target_two_frames_confirmed',{'first_stamp_ns':result.first_stamp_ns,'second_stamp_ns':result.second_stamp_ns,'target':a.target})
     elif before==0 and confirmer.candidate_count==1:
      n.record('target_first_frame',{'stamp_ns':d['stamp_ns'],'target':a.target})
  except (ValueError,TypeError):
   observations.clear();detection_not_before[0]=n.get_clock().now().nanoseconds;confirmer.clear_pending('STREAM_INVALID')
 sub=n.create_subscription(String,'/perception/objects',detect,10)
 def receive_color(m):
  now_ns=n.get_clock().now().nanoseconds
  stamp=Time.from_msg(m.header.stamp).nanoseconds;motion='unknown'
  rows=n.rows.get('/joint_states',[])
  recent=[r for r in rows if isinstance(r.get('stamp'),(int,float)) and 0<=stamp/1e9-r['stamp']<=.15 and isinstance(r.get('velocity'),list) and len(r['velocity'])==4 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in r['velocity'])]
  if recent and any(abs(v)>1e-6 for v in recent[-1]['velocity']):motion='moving'
  evidence_cache.receive(m,now_ns=now_ns,motion_state=motion)
 color_sub=n.create_subscription(Image,'/camera/d455/color/image_raw',receive_color,qos_profile_sensor_data) if visual_mode else None
 evidence_color_sub=n.create_subscription(Image,'/perception/evidence_color',receive_color,QoSProfile(depth=5,reliability=ReliabilityPolicy.RELIABLE)) if visual_mode else None
 camera_info=[]
 info_sub=n.create_subscription(CameraInfo,'/camera/d455/color/camera_info',lambda m:camera_info.append(m) or camera_info.__delitem__(slice(None,-1)),qos_profile_sensor_data)
 raw_nav=ActionClient(n,NavigateToPose,'/navigate_to_pose')
 nav=NavigationTransport(raw_nav,task_id=confirmer.task_id,make_goal_id=lambda:UUID(uuid=list(uuid.uuid4().bytes)),goal_bytes=_goal_bytes)
 handle=None;pending_goal_future=None;submission_uncertain=False;active=False;begin=None;photo=None;target_confirmed=None;error=None;child=None;returned=False;visited=[]
 def pose():
  t=buf.lookup_transform('map','base_footprint',Time());q=t.transform.rotation
  now_ns=n.get_clock().now().nanoseconds;stamp_ns=Time.from_msg(t.header.stamp).nanoseconds
  age_ns=now_ns-stamp_ns;limit_ns=max_tf_age(n.state)*1e9
  if not -100_000_000<=age_ns<=limit_ns:
   # Diagnostic only: never change the age limits or mask a rejected pose.
   try:
    n.record('pose_time_rejected',{'phase':phase,'stamp_ns':stamp_ns,'checked_ns':now_ns,'age_ms':age_ns/1e6,'max_age_ms':limit_ns/1e6,'future_tolerance_ms':100})
   except Exception:pass
   raise TaskError('LOCALIZATION_OR_MAP','POSE_STALE','Stale pose','localization')
  return [t.transform.translation.x,t.transform.translation.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
 def bind_localization_session():
  nonlocal expected_localization_context
  try:
   session=localization_session.bind()
   raw=os.environ.get('ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT')
   if os.environ.get('ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED')=='1' and not raw:
    raise LocalizationSessionError('managed task localization receipt missing')
   if raw:
    expected=parse_start_context(raw)
    verify_start_context(expected,task_id=confirmer.task_id,prefix=environment['map_prefix'],pgm_sha256=initial_map_hash,session=session,map_bundle_digest=initial_map_bundle['digest'])
    expected_localization_context=expected
  except LocalizationSessionError as exc:
   raise TaskError('LOCALIZATION_OR_MAP','LOCALIZATION_SESSION_INVALID',str(exc),'localization') from exc
 def check_localization_session(force=False):
  try:localization_session.check(force=force)
  except LocalizationSessionError as exc:
   raise TaskError('LOCALIZATION_OR_MAP','LOCALIZATION_SESSION_INVALID',str(exc),'localization') from exc
 def guard():
  if last_stage[0] and time.monotonic()-last_status_write[0]>=1:stage(*last_stage[0])
  if not active:
   if health_finalizing[0]:return
   if health_sender is not None and health_arming[0]:
    check_localization_session();pose()
    states=n.rows.get('/exploration/state',[])
    require(states and time.time()-states[-1]['receive_wall_s']<=1.6 and not n.state.get('ready_error'),
            'AUTHORITY_ARMING_INPUT_INVALID','Fresh safe supervisor state required while arming')
    elapsed=time.monotonic()-n.begin
    quiet=wheel_stop_evidence(n.rows.get('/joint_states',[]),elapsed,max(0.,elapsed-.6))
    require(quiet['verified'],'AUTHORITY_ARMING_WHEELS_MOVING','Wheels must remain stopped before first goal')
    report_execution_health('ARMING',True)
   elif not health_waiting[0]:report_execution_health('INITIALIZING',False)
   return
  check_localization_session()
  states=n.rows.get('/exploration/state',[])
  if not states or time.time()-states[-1]['receive_wall_s']>1.6:raise TaskError('SAFETY_GATE','SUPERVISOR_STATE_STALE','Independent supervisor stopped: '+str(n.state),'safety')
  if not n.state.get('enabled') or n.state.get('ready_error'):raise supervisor_error(n.state)
  if time.monotonic()-begin>a.max_seconds-2:raise TaskError('SAFETY_GATE','MISSION_DEADLINE','Mission hard deadline','safety')
  vision_required=a.operation!='return_home' and (not visual_mode or (phase!='return' and confirmation[0] is None))
  if vision_required and time.monotonic()-camera_received[0]>2:
   confirmer.clear_pending('STREAM_STALE')
   raise TaskError('VISION_UNAVAILABLE','DETECTION_STREAM_STALE','Fresh camera detections lost','perception')
  report_execution_health(('RETURNING' if phase=='return' else 'NAVIGATING') if handle is not None or pending_goal_future is not None else
   'CAPTURING' if child is not None else 'OBSERVING',True)
 def spin(seconds):
  end=time.monotonic()+seconds
  while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.03);guard()
 def wait(f,seconds):
  end=time.monotonic()+seconds
  while not f.done():
   spin(.03)
   if time.monotonic()>end:raise TaskError('RETURN_FAILED' if phase=='return' else 'NAVIGATION_FAILED','ACTION_TIMEOUT','Action timed out','navigation')
  return f.result()
 def verify_return_map_identity():
  # No new goal is sent while checking. Never query ROS from the file worker.
  if handle is not None or pending_goal_future is not None or submission_uncertain:
   raise TaskError('LOCALIZATION_OR_MAP','RETURN_GOAL_PENDING','Cannot verify return map with an unresolved navigation goal','localization')
  check_localization_session(force=True)
  guard();stage('returning','返航前核对地图配置与文件')
  def query_map_parameters():
   deadline=time.monotonic()+2
   while not map_parameters.service_is_ready():
    if time.monotonic()>=deadline:raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_SERVICE_UNAVAILABLE','SLAM map parameter service unavailable before return','localization')
    spin(.03)
   try:future=map_parameters.call_async(GetParameters.Request(names=['map_file_name','mode']))
   except Exception as exc:raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_QUERY_FAILED','SLAM map parameter query failed before return','localization') from exc
   deadline=time.monotonic()+3
   while not future.done():
    if time.monotonic()>=deadline:raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_QUERY_TIMEOUT','SLAM map parameter query timed out before return','localization')
    spin(.03)
   if time.monotonic()>=deadline:raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_QUERY_TIMEOUT','SLAM map parameter query timed out before return','localization')
   try:return future.result()
   except Exception as exc:raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_QUERY_FAILED','SLAM map parameter response failed before return','localization') from exc
  try:
   verify_slam_parameters(query_map_parameters().values,environment['map_prefix'])
   bundle=snapshot_with_spin(environment['map_prefix'],spin,expected=initial_map_bundle['digest'])
   digest=bundle['files']['.pgm']['sha256']
   # Disk I/O may take several seconds. Re-query instead of treating the
   # parameter response from before that I/O as still current. This narrows
   # the race; it cannot establish an atomic in-memory map identity.
   verify_slam_parameters(query_map_parameters().values,environment['map_prefix'])
  except (MapBundleError,MapIdentityError,AttributeError) as exc:
   raise TaskError('LOCALIZATION_OR_MAP','RETURN_MAP_IDENTITY_UNCONFIRMED',str(exc),'localization') from exc
  guard()
  check_localization_session(force=True)
  # This is parameter + disk evidence only, not proof of in-memory map contents.
  n.record('return_map_identity_checked',{'configured_prefix':environment['map_prefix'],'disk_pgm_sha256':digest,'disk_bundle_digest':bundle['digest'],'proves_in_memory_map':False})
 def stopped():
  started=time.monotonic()-n.begin;end=time.monotonic()+4;evidence=None
  while time.monotonic()<end:
   spin(.05);rows=n.rows.get('/joint_states',[])
   evidence=wheel_stop_evidence(rows,time.monotonic()-n.begin,started)
   if evidence['verified']:return
  raise RuntimeError('Four-wheel stop not verified: '+str((evidence or {}).get('reason','no_samples')))
 candidate_pause_until=0.
 def go(p,watch_candidates=False):
  nonlocal handle,pending_goal_future,submission_uncertain,candidate_pause_until,navigation_failure
  if handle is not None or pending_goal_future is not None or submission_uncertain:
   raise TaskError('CANCEL_FAILED','NAVIGATION_GOAL_UNRESOLVED','Previous navigation goal is unresolved','safety')
  guard();check_localization_session(force=True);g=NavigateToPose.Goal();g.pose.header.frame_id='map';g.pose.header.stamp=n.get_clock().now().to_msg();g.pose.pose.position.x,g.pose.pose.position.y=map(float,p[:2]);g.pose.pose.orientation.z,g.pose.pose.orientation.w=math.sin(p[2]/2),math.cos(p[2]/2)
  stage('returning' if phase=='return' else 'searching','正在返航' if phase=='return' else '正在前往观察点')
  n.record('search_goal',{'pose':p});submission_uncertain=True
  pending_goal_future=nav.send_goal_async(g)
  if pending_goal_future is None or not callable(getattr(pending_goal_future,'done',None)) or not callable(getattr(pending_goal_future,'result',None)):
   raise TaskError('NAVIGATION_FAILED','GOAL_SUBMISSION_UNCERTAIN','Navigation submission returned no valid future','navigation')
  submission_uncertain=False
  accepted_handle=wait(pending_goal_future,5)
  if accepted_handle is None or type(getattr(accepted_handle,'accepted',None)) is not bool:
   # Preserve the pending future so cleanup cannot mistake missing/malformed
   # acceptance for a rejected goal or a completed navigation operation.
   raise TaskError('NAVIGATION_FAILED','GOAL_ACCEPTANCE_INVALID','Navigation acceptance is unconfirmed','navigation')
  if accepted_handle.accepted is False:
   pending_goal_future=None
   raise TaskError('RETURN_FAILED' if phase=='return' else 'NAVIGATION_FAILED','GOAL_REJECTED','Navigation goal rejected','navigation')
  handle=accepted_handle;pending_goal_future=None
  result_future=handle.get_result_async();deadline=time.monotonic()+75
  while not result_future.done():
   spin(.03)
   if time.monotonic()>deadline:raise TaskError('RETURN_FAILED' if phase=='return' else 'NAVIGATION_FAILED','ACTION_TIMEOUT','Action timed out','navigation')
   if visual_mode and watch_candidates and confirmation[0] is not None and not result_future.done():
    stage('stopping_candidate','识别到'+label+'，正在取消导航并停车')
    n.record('navigation_cancel_requested',{'reason':'target_two_frames_confirmed'})
    cancel=wait(handle.cancel_goal_async(),5)
    if not cancellation_acknowledged(cancel,handle.goal_id) and not result_future.done():raise TaskError('CANCEL_FAILED','CANCEL_REJECTED','Confirmed target cancellation rejected or goal mismatch','safety')
    terminal=wait(result_future,5)
    if not navigation_terminal(getattr(terminal,'status',None)) or terminal.status not in (4,5):raise TaskError('CANCEL_FAILED','UNEXPECTED_TERMINAL_STATUS','Confirmed target stop failed: '+str(getattr(terminal,'status',None)),'safety')
    n.record('navigation_terminal_confirmed',{'status':terminal.status});handle=None;skills.stop_and_verify();n.record('wheels_stopped',{})
    return False
   if not visual_mode and watch_candidates and time.monotonic()>=candidate_pause_until and observations:
    now=n.get_clock().now().nanoseconds;latest=latest_frame(observations,now)
    candidate=bottle_candidate(latest,now) if latest else None
    if candidate is not None and not result_future.done():
     stage('stopping_candidate','发现'+label+'候选，正在取消导航并停车')
     n.record('moving_candidate_stop',{'candidate':candidate,'source_stamp_ns':latest['stamp_ns']})
     cancel=wait(handle.cancel_goal_async(),5)
     if not cancellation_acknowledged(cancel,handle.goal_id):raise TaskError('CANCEL_FAILED','CANCEL_REJECTED','Candidate stop cancellation rejected or goal mismatch','safety')
     terminal=wait(result_future,5)
     if not navigation_terminal(getattr(terminal,'status',None)) or terminal.status not in (4,5):raise TaskError('CANCEL_FAILED','UNEXPECTED_TERMINAL_STATUS','Candidate stop failed: '+str(getattr(terminal,'status',None)),'safety')
     handle=None;skills.stop_and_verify();candidate_pause_until=time.monotonic()+search_policy['candidate_cooldown_s']
     return False
  result=result_future.result()
  if not navigation_terminal(getattr(result,'status',None)):
   raise TaskError('CANCEL_FAILED','NAVIGATION_RESULT_INVALID','Navigation result has no valid terminal status','safety')
  handle=None
  if result.status!=4:
   navigation_failure={'status':result.status,'phase':phase,'observed_unix_s':time.time()}
   raise TaskError('RETURN_FAILED' if phase=='return' else 'NAVIGATION_FAILED','NAVIGATION_RESULT_FAILED','Navigation failed: '+str(result.status),'navigation')
  skills.stop_and_verify();current=pose()
  if math.dist(current[:2],p[:2])>.20 or abs(math.remainder(current[2]-p[2],2*math.pi))>.3:raise RuntimeError('Arrival pose outside tolerance')
  n.record('search_arrival',{'pose':current});return True
 def inspect():
  nonlocal child,photo,capture_warning,target_confirmed
  if visual_mode:
   stage('observing','正在观察'+label)
   observation_start=n.get_clock().now().nanoseconds
   end=time.monotonic()+search_policy['capture']['station_observe_s']
   while confirmation[0] is None and time.monotonic()<end:spin(.05)
   stamps_observed=[m['stamp_ns'] for m in observations if m.get('stamp_ns',0)>=observation_start]
   if stamps_observed:ledger.add(pose(),stamps_observed)
   return confirmation[0]
  stage('observing','停车观察'+label+'候选')
  confirmed=False
  hint=CandidateContinuity(a.target)
  def collect(seconds):
   end=time.monotonic()+seconds
   while time.monotonic()<end:
    spin(.05)
    if observations:hint.observe(observations[-1],n.get_clock().now().nanoseconds)
  # Two stationary three-second windows; at most one bounded centering turn
  # between them. Use image bearing only, never invent a target distance.
  for attempt in range(2):
   observations.clear();collect(3)
   now=n.get_clock().now().nanoseconds
   latest=latest_frame(observations,now)
   fresh_present=bool(latest and bottle_candidate(latest,now) is not None)
   if hint.should_recheck(now,fresh_present) and time.monotonic()-begin < a.max_seconds-search_policy['return_reserve_s']:
    n.record('candidate_brief_recheck',{'reason':'recent_same_view_candidate','max_wait_s':1.2,'old_candidate_used_for_motion':False})
    stage('observing','候选短暂消失，停车重新观察')
    collect(1.2)
    now=n.get_clock().now().nanoseconds
   confirmed=repeated_bottle(list(observations),now)
   # Diagnostics only. Failure to summarize must never affect task control.
   try:
    diagnostic=summarize_window(list(observations),now,a.target)
    diagnostic['confirmed']=confirmed
    observation_diagnostics.append(diagnostic)
   except Exception as exc:
    n.record('observation_diagnostic_error',{'error':repr(exc)})
   ledger.add(pose(),[m['stamp_ns'] for m in observations if m.get('status')=='ok' and 0<=now-m.get('stamp_ns',0)<=3_000_000_000])
   n.record('station_observation',{'pose':pose(),'confirmed_bottle':confirmed,
                                 'centering_attempt':attempt,'frames':list(observations)})
   m=latest_frame(observations,now);ci=camera_info[-1] if camera_info else None;o=bottle_candidate(m,now) if m else None
   candidate={'frame_id':m.get('frame_id'),'stamp_ns':m['stamp_ns'],'box_xyxy':o['box_xyxy']} if o else None
   camera={'frame_id':ci.header.frame_id,'stamp_ns':Time.from_msg(ci.header.stamp).nanoseconds,'cx':ci.k[2],'width':ci.width} if ci else None
   decision=decide_observation(candidate,camera,confirmed,attempt,time.monotonic()-begin,a.max_seconds)
   n.record('observation_decision',decision);confirmed=decision['confirmed']
   if decision['decision']=='capture':break
   if decision['decision']=='observe_again':
    if attempt==0 and empty_view_sufficient(observations,now,a.target,search_policy):
     n.record('empty_view_complete',{'frames':len(observations),'reason':'well_sampled_no_candidate','coverage_guaranteed':False})
     break
    continue
   if decision['decision']=='finish_unconfirmed':break
   pixel_error=decision['pixel_error']
   tc=buf.lookup_transform('base_link',m['frame_id'],Time(nanoseconds=m['stamp_ns']))
   ray=transform_point(camera_point(dict(o,depth_z_m=1.0),ci),tc.transform)
   ray-= [tc.transform.translation.x,tc.transform.translation.y,tc.transform.translation.z]
   angle=centering_angle(ray);current=pose()
   n.record('center_candidate',{'pixel_error':pixel_error,'yaw_delta_rad':angle,'confidence':o.get('confidence'),'bearing_only':True})
   go([current[0],current[1],current[2]+angle])
   hint=CandidateContinuity(a.target)
   stage('observing','居中后重新观察')
  if not confirmed:
   if target_confirmed is None:target_confirmed=False
   return False
  target_confirmed=True
  stage('capturing','目标已确认，保存照片及坐标')
  skills.stop_and_verify();n.record('bottle_candidate',{'observations':list(observations)[-3:]})
  env=dict(os.environ,ROS_DOMAIN_ID='0',ROS_LOCALHOST_ONLY='0')
  with (a.output/'capture_stdout.json').open('w') as out,(a.output/'capture_stderr.log').open('w') as err:
   child=subprocess.Popen(['bash',str(Path(__file__).with_name('capture_object.sh')),'--target',a.target,'--require-map-position','--require-search-target','--timeout',str(search_policy['capture_timeout_s'])],env=env,stdout=out,stderr=err,start_new_session=True)
   end=time.monotonic()+18
   while child.poll() is None:
    spin(.05)
    if time.monotonic()>end:raise capture_error('CAPTURE_TIMEOUT','Capture timeout')
   if child.returncode==2:
    result=json.loads((a.output/'capture_stdout.json').read_text())
    if result.get('reason')!='no_qualified_frame':raise capture_error('CAPTURE_UNEXPECTED_RESULT','Capture failed; unexpected result')
    guard();pose();skills.stop_and_verify()
    capture_warning='拍照窗口内没有满足识别、深度和图像时刻TF要求的照片；目标未确认'
    n.record('capture_unconfirmed',{'reason':capture_warning})
    stage('returning','照片未确认，安全条件正常，准备返航')
    return True
   if child.returncode!=0:raise capture_error('CAPTURE_PROCESS_FAILED','Capture failed; see evidence')
  result=json.loads((a.output/'capture_stdout.json').read_text());meta=json.loads((Path(result['saved'])/'metadata.json').read_text())
  require_photo(meta,a.target,time.time_ns())
  photo=result;return True
 def check_photo_navigation_idle():
  if handle is not None or pending_goal_future is not None or submission_uncertain:
   raise RuntimeError('Photo requires independently confirmed navigation terminal state')
 def attach_photo_job(job):
  nonlocal child
  child=job
 def photo_position(evidence,frame):
  selected=evidence.second_detection if frame.stamp_ns==evidence.second_stamp_ns else evidence.first_detection
  try:
   ci=camera_info[-1] if camera_info else None
   reason=validate_evidence_inputs(selected,ci,frame,Time.from_msg(ci.header.stamp).nanoseconds if ci else None)
   if reason:raise ValueError(reason)
   transform=buf.lookup_transform('map',frame.frame_id,Time(nanoseconds=frame.stamp_ns))
   point=transform_point(camera_point(selected,ci),transform.transform)
   return {'frame_id':'map','x_m':float(point[0]),'y_m':float(point[1]),'z_m':float(point[2]),'source':'image_time_tf_and_roi_depth','approximate':True},None
  except Exception as exc:
   reason=position_error_reason(exc)
   n.record('photo_position_unavailable',{'reason':reason,'source_stamp_ns':frame.stamp_ns})
   return None,reason
 def observe_and_save():
  nonlocal photo,capture_warning,target_confirmed
  observed=skills.observe_target()
  if not visual_mode:return observed  # explicit historical strict path
  if observed is None:return False
  target_confirmed=True;stage('capturing','已识别'+label+'，正在保存照片')
  result=skills.save_visual_evidence(observed)
  photo,capture_warning=result.photo,result.warning
  return True  # recognition and successful photo remain separate outcomes
 def mission_phase(value):
  nonlocal phase
  phase=value
 def pause_after_return():
  nonlocal active
  n.set_enabled(False);active=False
 def run_mission():
  nonlocal returned,visited
  try:mission.run(begin)
  finally:
   # Preserve partial evidence on errors; completion does not prove final stop.
   returned=mission.returned;visited=mission.visited
 def verify_paused_supervisor():
  require(n.state.get('external_navigation') is True and n.state.get('motion_output') is True and n.state.get('enabled') is False,'SUPERVISOR_MODE_MISMATCH',n.state)
  require(type(n.state.get('max_run_s')) in (int,float) and math.isfinite(n.state['max_run_s']) and abs(n.state['max_run_s']-a.max_seconds)<.01,'SUPERVISOR_DURATION_MISMATCH','Supervisor duration mismatch')
  if n.state.get('ready_error'):raise supervisor_error(n.state)
  expected_output='foundation_lease_guard' if health_sender is not None else 'scan_cmd_vel_guard'
  require(n.summary()['publishers']['/cmd_vel']==[expected_output],'VELOCITY_PUBLISHER_CONFLICT','Unexpected final command publisher')
  require(sum(p.node_name=='rosdemo_base_driver' for p in n.get_subscriptions_info_by_topic('/cmd_vel'))==1,'CHASSIS_SUBSCRIBER_CONFLICT','Expected exactly one real chassis subscriber')
  require(n.state.get('patrol_bounds')==environment['rectangle'],'SUPERVISOR_BOUNDS_MISMATCH','Supervisor/search bounds differ')
  require(sum(p.node_name=='exploration_session' for p in n.get_subscriptions_info_by_topic('/central_patrol/heartbeat'))==1,'SUPERVISOR_HEARTBEAT_CONFLICT','Expected one exploration supervisor heartbeat subscriber')
  require(not n.get_publishers_info_by_topic('/relocalization/cmd_vel_disabled'),'MANUAL_CONTROL_CONFLICT','Disabled relocalization input still has a publisher')
  states=n.rows.get('/exploration/state',[])
  age=time.monotonic()-n.begin-states[-1]['elapsed_s'] if states else float('inf')
  require(0<=age<=1.6,'SUPERVISOR_STATE_STALE','Fresh paused supervisor state required before enable')
 def interrupt(sig,frame):raise KeyboardInterrupt
 signal.signal(signal.SIGTERM,interrupt)
 try:
  require(nav.wait_for_server(timeout_sec=8),'NAVIGATION_SERVER_UNAVAILABLE','Nav2 missing',code='NAVIGATION_FAILED',module='navigation');spin(5)
  verify_paused_supervisor()
  bind_localization_session()
  map_parameters=n.create_client(GetParameters,'/slam_toolbox/get_parameters')
  require(map_parameters.wait_for_service(timeout_sec=3),'MAP_SERVICE_UNAVAILABLE','SLAM map identity unavailable',code='LOCALIZATION_OR_MAP',module='localization')
  loaded=wait(map_parameters.call_async(GetParameters.Request(names=['map_file_name','mode'])),3)
  try:verify_slam_parameters(loaded.values,environment['map_prefix'])
  except (MapIdentityError,AttributeError) as exc:raise TaskError('LOCALIZATION_OR_MAP','MAP_CONFIGURATION_MISMATCH',str(exc),'localization') from exc
  check_localization_session(force=True)
  stopped();actual_start=pose()
  if recovery:home=list(recovery['home'])
  else:require_in_doorway(actual_start,doorway,doorway_radius);home=list(actual_start)
  # Generate a completely new route while motion is still paused. The only
  # position input is live robot TF, never the checkpoint's parked/target pose.
  try:plan=prepare_with_spin(environment,{'robot_pose':actual_start,'return_pose':home},spin)
  except TimeoutError as exc:raise TaskError('NAVIGATION_FAILED','SEARCH_PLANNING_TIMEOUT',str(exc),'navigation') from exc
  plan['return_pose']=home;plan['home_policy']='task_departure_within_doorway'
  if a.operation!='return_home':require(bool(plan['stations']),'NO_SAFE_SEARCH_STATIONS','No safe search stations',code='NAVIGATION_FAILED',module='navigation')
  require(plan['map_sha256']==initial_map_hash,'MAP_CHANGED_DURING_PREPARATION','Map changed during preparation',code='LOCALIZATION_OR_MAP',module='localization')
  (a.output/'fresh_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
  observations.clear();camera_received[0]=0.;detection_not_before[0]=n.get_clock().now().nanoseconds
  confirmer.reset(os.environ.get('ROSDEMO_TASK_ID') or a.output.name,detection_not_before[0])
  spin(3);stopped()
  if n.state.get('ready_error'):raise supervisor_error(n.state)
  require(n.state.get('enabled') is False,'SUPERVISOR_NOT_PAUSED',n.state)
  current=pose()
  if not recovery:require_in_doorway(current,doorway,doorway_radius)
  require(math.dist(current[:2],actual_start[:2])<.10,'ROBOT_MOVED_DURING_PREPARATION','Robot moved during planning',code='LOCALIZATION_OR_MAP',module='localization')
  if a.operation!='return_home' and time.monotonic()-camera_received[0]>1:raise RuntimeError('Camera not fresh')
  if visual_mode and a.operation!='return_home' and not evidence_cache.has_recent_frame(n.get_clock().now().nanoseconds):
   raise RuntimeError('Fresh RGB evidence image unavailable before motion')
  if visual_mode and a.operation!='return_home' and not any(p.node_name=='rosdemo_object_detector' for p in n.get_publishers_info_by_topic('/perception/evidence_color')):
   raise RuntimeError('Evidence image publisher unavailable; restart vision with the updated detector before motion')
  if not visual_mode:
   parameters=n.create_client(GetParameters,'/controller_server/get_parameters')
   require(parameters.wait_for_service(timeout_sec=3),'CONTROLLER_PARAMETERS_UNAVAILABLE','Controller parameter service missing',code='NAVIGATION_FAILED',module='navigation')
   configured=wait(parameters.call_async(GetParameters.Request(names=['goal_checker.yaw_goal_tolerance'])),3)
   require(len(configured.values)==1 and configured.values[0].type==3 and 0<configured.values[0].double_value<=.04,'CONTROLLER_YAW_TOLERANCE','Load nav2_object_search.yaml for centering yaw tolerance',code='NAVIGATION_FAILED',module='navigation')
  photo_skill=VisualEvidenceSkill(
   task_id=os.environ.get('ROSDEMO_TASK_ID') or a.output.name,target=a.target,cache=evidence_cache,
   check_navigation_idle=check_photo_navigation_idle,stop_and_verify=stopped,guard=guard,spin=spin,
   position=photo_position,
   make_job=lambda evidence,frame,mapped,reason:EvidenceWriteJob(Path.home()/'rosdemo_photos',evidence,frame,map_target_position=mapped,position_unavailable_reason=reason,timeout_s=search_policy['capture_timeout_s']),
   attach_job=attach_photo_job,terminate_job=terminate_capture,record=n.record,
   timeout_error=lambda:capture_error('CAPTURE_TIMEOUT','Evidence write timed out'))
  skills=make_search_skills(go,inspect,adapter_mode,policy=effective_policy,stop_and_verify=stopped,verify_return=lambda target:require_at_home(pose(),target),save_visual_evidence=photo_skill.run)
  if adapter_mode=='delegate':
   skill_contracts=SynchronousSearchContracts(skills,task_id=confirmer.task_id,target=a.target,
    context_ref=contract_digest({'assurance':'legacy_session_schema2','start':expected_localization_context,
                                 'publisher':localization_session.report(),'map_bundle_digest':initial_map_bundle['digest']}),
    policy_digest=contract_digest(asdict(effective_policy)),check_context=check_localization_session,
    record=n.record,timeout_s=a.max_seconds)
   skills=skill_contracts
  mission=SearchMission(
   task_id=confirmer.task_id,map_revision=initial_map_bundle['digest'],operation=a.operation,
   stations=plan['stations'],departure=home,max_stations=a.max_stations,
   max_seconds=a.max_seconds,return_reserve_s=search_policy['return_reserve_s'],skills=skills,
   observe_and_save=observe_and_save,has_locked_target=lambda:visual_mode and confirmation[0] is not None,
   seen=ledger.seen,verify_return_map=verify_return_map_identity,guard=guard,
   on_phase=mission_phase,pause_after_return=pause_after_return,record=n.record)
  try:snapshot_with_spin(environment['map_prefix'],spin,expected=initial_map_bundle['digest'])
  except MapBundleError as exc:raise TaskError('LOCALIZATION_OR_MAP','MAP_BUNDLE_CHANGED',str(exc),'localization') from exc
  # Disk checks may have taken seconds. Re-evaluate paused state and pose
  # after them, rather than enabling with the earlier readiness observation.
  stopped();verify_paused_supervisor()
  current=pose()
  require(math.dist(current[:2],actual_start[:2])<.10,'ROBOT_MOVED_DURING_PREPARATION','Robot moved before enable',code='LOCALIZATION_OR_MAP',module='localization')
  if a.operation!='return_home':
   require(time.monotonic()-camera_received[0]<=1,'DETECTION_STREAM_STALE','Camera not fresh before enable',code='VISION_UNAVAILABLE',module='perception')
   if visual_mode:require(evidence_cache.has_recent_frame(n.get_clock().now().nanoseconds),'EVIDENCE_IMAGE_STALE','Fresh RGB evidence image unavailable before enable',code='VISION_UNAVAILABLE',module='perception')
  check_localization_session(force=True)
  if health_sender is not None:
   # No navigation goal/enable before Manager acknowledges an actual ACTIVE
   # lease and bound final source. A health report cannot authorize itself.
   def activation_pump(seconds):
    spin(seconds);check_localization_session();verify_paused_supervisor();pose()
    report_execution_health('READY_PAUSED',True)
   health_waiting[0]=True
   try:
    activation_pump(.02)
    health_sender.wait_active(pump=activation_pump)
   finally:health_waiting[0]=False
  health_arming[0]=health_sender is not None
  n.set_enabled(True);begin=time.monotonic();spin(1.2);active=True;health_arming[0]=False;guard()
  run_mission()
 except KeyboardInterrupt:error='Operator interrupted';error_observed_unix_s=time.time()
 except TaskError as exc:error=repr(exc);error_detail=exc.detail;error_observed_unix_s=time.time()
 except AuthorityError as exc:
  failure=TaskError('SAFETY_GATE',exc.code,'Runtime control authority unavailable or changed','control')
  error=repr(failure);error_detail=failure.detail;error_observed_unix_s=time.time()
 except Exception as exc:error=repr(exc);error_observed_unix_s=time.time()
 finally:
  # Also cancel through the supervisor if an action acceptance timed out:
  # a pending server goal may exist even without a local handle.
  active=False
  health_finalizing[0]=True;health_arming[0]=False;health_waiting[0]=False
  signal.signal(signal.SIGINT,signal.SIG_IGN);signal.signal(signal.SIGTERM,signal.SIG_IGN)
  if health_sender is not None:
   try:health_sender.report('FINALIZING',ready=False,
       navigation=nav.control_observation() if health_sender.bootstrap['schema_version']==2 else None)
   except Exception:pass
  stop_collection_started=[None];pause_ack_time=[None];pause_evidence=[None]
  def pause_supervisor():
   n.set_enabled(False)
   pause_ack_time[0]=time.monotonic()-n.begin
  def collect_stop_feedback():
   stop_collection_started[0]=time.monotonic()-n.begin
   spin(2)
  def verify_supervisor_pause():
   pause_evidence[0]=supervisor_pause_evidence(n.rows.get('/exploration/state',[]),time.monotonic()-n.begin,pause_ack_time[0])
   if not pause_evidence[0]['verified']:raise RuntimeError('Supervisor pause unconfirmed: '+pause_evidence[0]['reason'])
  cleanup_errors=cleanup([
   ('cancel_heartbeat_timer',timer.cancel),
   ('disable_heartbeat',lambda:hb.publish(Bool(data=False))),
   ('pause_supervisor',pause_supervisor),
   ('resolve_pending_navigation',lambda:resolve_pending_navigation(pending_goal_future,submission_uncertain,lambda f,**kw:rclpy.spin_until_future_complete(n,f,**kw))),
   ('cancel_navigation',lambda:cancel_navigation(handle,lambda f,**kw:rclpy.spin_until_future_complete(n,f,**kw))),
   ('terminate_capture',lambda:terminate_capture(child)),
   ('collect_stop_feedback',collect_stop_feedback),
   ('verify_supervisor_pause',verify_supervisor_pause),
  ])
  rows=n.rows.get('/joint_states',[])
  evidence=wheel_stop_evidence(rows,time.monotonic()-n.begin,stop_collection_started[0])
  if any(e['step']=='collect_stop_feedback' for e in cleanup_errors):
   evidence=dict(evidence,verified=False,reason='collection_failed')
  zero=evidence['verified']
  if cleanup_errors and error is None:
   error='Search cleanup incomplete'
   error_detail=TaskError('CANCEL_FAILED','CLEANUP_INCOMPLETE',error,'safety').detail
  report={'target':a.target,'skill_adapter':adapter_mode,'perception_result':{'target_confirmed':target_confirmed,'recognized_and_photographed':photo is not None,'map_position_confirmed':(photo.get('position_status')=='estimated') if photo else None},'observation_summary':ledger.summary(),'observation_diagnostics':observation_diagnostics,'operation':a.operation,'map_prefix':environment['map_prefix'],'map_sha256':initial_map_hash,'capture_warning':capture_warning,'recovery_source':str(a.recovery_result) if recovery else None,'phase':phase,'error':error,'home':home,'actual_start':actual_start,'home_policy':'task_departure_within_doorway','returned':returned,'photo':photo,'visited':visited,'stopped_verified':zero,'complete_search_coverage':False,'velocity_publisher_created':False,'history_policy':'fresh_search_environment_only','history_loaded':False}
  report['disk_map_bundle']=initial_map_bundle
  report['localization_publisher_session']=localization_session.report()
  report['localization_start_context']={'preflight_bound':expected_localization_context is not None,'receipt':expected_localization_context}
  report['skill_contracts']=skill_contracts.summary() if skill_contracts is not None else None
  report['search_sequence']={'task_id':mission.task_id,'map_revision':mission.map_revision,'map_revision_basis':'sha256_manifest_artifacts_v1','proves_live_map_session':False,'search_end_reason':mission.search_end_reason,'sequence_finished':mission.finished,'complete_visual_coverage':False} if mission is not None else None
  report['search_recognition_mode']=effective_policy.mode
  report['recognition_reasons']=dict(recognition_reasons)
  report['perception_result']['depth_available']=photo.get('depth_available') if photo else None
  if confirmation[0] is not None:
   report['perception_result']['target_confirmed']=True
   report['confirmation_evidence']={'confirmation_rule':'two_distinct_frames','target':a.target,'first_stamp_ns':confirmation[0].first_stamp_ns,'second_stamp_ns':confirmation[0].second_stamp_ns,'confirmed_at_ns':confirmation[0].confirmed_at_ns}
  report['error_detail']=error_detail
  report['cleanup_errors']=cleanup_errors
  report['wheel_stop_evidence']=evidence
  report['supervisor_pause_evidence']=pause_evidence[0]
  report['navigation_result']=navigation_failure
  report['navigation_identity']=nav.report()
  if navigation_failure and error_detail and error_detail.get('reason')=='NAVIGATION_RESULT_FAILED':
   fault=nearby_base_fault(navigation_failure,n.rows.get('/diagnostics',[])+n.rows.get('/exploration/state',[]))
   if fault:
    report['navigation_error_detail']=error_detail
    report['base_fault_evidence']=fault
    report['error_detail']={'schema_version':1,'code':'BASE_FAULT','reason':'BASE_FAULT_NEAR_NAVIGATION_FAILURE','module':'base'}
  if (report.get('error_detail') or {}).get('code')=='BASE_FAULT':
   try:
    from framework.wheel_fault_evidence import build as build_wheel_fault_evidence
    from framework.persistence import write_json
    fault_time=(report.get('base_fault_evidence') or {}).get('received_unix_s',error_observed_unix_s)
    wheel_evidence=build_wheel_fault_evidence(n.rows,fault_time)
    evidence_path=a.output/'wheel_fault_window.json';write_json(evidence_path,wheel_evidence)
    report['wheel_fault_evidence']={'path':str(evidence_path),'counts':wheel_evidence['counts_before_truncation'],'truncated':wheel_evidence['truncated'],'wheel_targets_available':False}
   except (OSError,ValueError,TypeError,OverflowError) as exc:
    report['wheel_fault_evidence_error']=type(exc).__name__
  report=bind_task_id(report,os.environ.get('ROSDEMO_TASK_ID'))
  report=normalize_result(report,'find_object')
  report['outcome']=describe(report)
  try:
   # Preserve stop evidence even if the optional progress/summary write fails.
   from framework.persistence import write_json
   write_json(a.output/'result.json',report)
   stage('finished',report['outcome']['message'])
   (a.output/'SUMMARY.txt').write_text(render(report,a.output)+'\n')
   print(json.dumps(report,indent=2),flush=True);print(render(report,a.output),flush=True)
  finally:
   release_errors=cleanup(([('close_execution_health',health_sender.close)] if health_sender is not None else [])+[('close_log',n.file.close),('destroy_action',nav.destroy),('destroy_node',n.destroy_node),('shutdown_ros',rclpy.try_shutdown)])
   if release_errors:print(json.dumps({'release_errors':release_errors}),file=sys.stderr,flush=True)
 if error:raise SystemExit(1)
if __name__=='__main__':main()
