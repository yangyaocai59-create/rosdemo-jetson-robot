"""One goal source, existing independent safety supervisor, no velocity publisher."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,json,math,operator,os,signal,subprocess,time,shutil,uuid
import numpy as np
import yaml
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from rclpy.time import Time
from action_msgs.srv import CancelGoal
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.msg import CostmapFilterInfo
from nav2_msgs.action import ComputePathToPose,NavigateToPose
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool,String
from std_srvs.srv import Trigger,SetBool
from slam_toolbox.srv import SerializePoseGraph
from tf2_ros import Buffer,TransformListener
from visualization_msgs.msg import Marker,MarkerArray
from unique_identifier_msgs.msg import UUID
from .core import Grid,validate_config,envelope,permitted_center,permitted_space,pose_near,home_waypoints,frontier_candidates,check_path,approach_goal,RetryBook,CompletionGate,ReachedViewpoints,selectable_frontiers,StableInputs,planning_buffer
from .stop_evidence import WheelStopTracker,MappingStopHandoff
from .navigation_identity import load_navigation_transport_type


def _goal_bytes(value):
    raw=getattr(value,'uuid',None)
    try:
        # Humble's generated UUID uses numpy.uint8, not Python int. Match
        # the established search adapter's integer-index conversion, while
        # rejecting booleans, floats, invalid ranges and the empty UUID.
        if len(raw)!=16 or any(isinstance(v,(bool,np.bool_)) for v in raw):return None
        values=[operator.index(v) for v in raw]
        if any(not 0<=v<=255 for v in values):return None
        result=bytes(values)
        return result if any(result) else None
    except (TypeError,ValueError,OverflowError):return None


class RoomMapper(Node):
    def __init__(self,session_directory=None,*,execution_artifact=None):
        self._managed_execution=execution_artifact is not None
        self._managed_activated=False
        # Managed configuration is supplied by the inherited parent channel,
        # never by ambient ROS arguments or a public start service.
        super().__init__('room_mapper',use_global_arguments=not self._managed_execution)
        self.declare_parameter('session_directory',str(session_directory) if session_directory else '');self.folder=Path(self.get_parameter('session_directory').value)
        self.task_id=os.environ.get('ROSDEMO_TASK_ID') or 'mapping-'+hashlib.sha256(str(self.folder.resolve()).encode()).hexdigest()[:32]
        from .session_plan import load_session_plan
        if self._managed_execution:
            from .managed_executor import load_prepared_session
            session,artifacts=load_prepared_session(execution_artifact)
            if str(self.folder)!=execution_artifact['session_directory']:
                raise ValueError('Managed mapping directory changed')
        else:session,artifacts=load_session_plan(self.folder,allow_legacy=True)
        self.c=validate_config(yaml.safe_load(artifacts['room.yaml']))
        self.reached=ReachedViewpoints(session.get('visited_viewpoints',[]));self.navigation_target=None
        self.startup_stability=StableInputs(self.c['startup_ready_stable_s'])
        checker=yaml.safe_load(artifacts['nav2.yaml'])['controller_server']['ros__parameters']['goal_checker'] if 'nav2.yaml' in artifacts else {}
        self.goal_xy_tolerance=float(checker.get('xy_goal_tolerance',.10));self.goal_yaw_tolerance=float(checker.get('yaw_goal_tolerance',.15))
        self.resume_return_only=session.get('resume_stage')=='return'
        self.corner_entry_completed=bool(session.get('corner_entry_completed',False))
        self.corner_entry_active=self.c.get('rectangle_anchor')=='start_corner' and (not self.corner_entry_completed or self.resume_return_only or session.get('depart_from_home',False))
        self.log=(self.folder/'events.jsonl').open('a',buffering=1)
        self.phase='WAITING_INPUTS' if session.get('autostart',False) else 'PAUSED';self.reason='Waiting for fresh sensors, map, TF and safety gates' if self.phase=='WAITING_INPUTS' else 'Ready for explicit start';self.startup_requested=time.monotonic();self.map_observations=0;self.last_map_stamp=None
        self.map=None;self.costmap=None;self.map_received=0.;self.cost_received=0.
        self.supervisor={};self.super_received=0.;self.wheels=None;self.wheels_received=0.;self.stop_tracker=WheelStopTracker();self.stop_handoff=None;self.nav_submission_uncertain=False
        self.start_pose=session.get('original_start_pose');self.pose=None;self.session_started=None;self.goal=None;self.goal_handle=None;self.pending=None;self.action_epoch=0;self.goal_role='exploration'
        self.mapping_complete=bool(session.get('resume_mapping_complete',False));self.mapping_finish_reason=session.get('resume_mapping_finish_reason');self.returning=False;self.return_state='NOT_REQUESTED';self.return_reason='';self.return_deadline=None;self.return_attempts=0;self.return_next_plan=0.;self.return_targets=[];self.return_leg=0;self.motion_seen=False;self.after_save='final'
        self.goal_started=None;self.worker=None;self.next_plan=0.;self.analysis=None;self.last_candidates=[]
        self.pool=ThreadPoolExecutor(max_workers=1);self.retry=RetryBook(self.c['retry_delay_s'],self.c['max_goal_attempts'])
        self.complete=CompletionGate(self.c['completion_stable_s']);self.blocked_since=None;self.last_area=0.;self.last_progress=time.monotonic()
        self.resume_after_save=False;self.save_label=None;self.save_pending=None;self.save_future=None;self.last_save=None;self.saved_count=0;self.last_checkpoint=time.monotonic();self.stop_cause=None
        self.tf=Buffer();self.listener=TransformListener(self.tf,self)
        latched=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.subs=[self.create_subscription(OccupancyGrid,'/map',self.on_map,latched),
          self.create_subscription(OccupancyGrid,'/global_costmap/costmap',self.on_costmap,latched),
          self.create_subscription(String,'/exploration/state',self.on_supervisor,latched),
          self.create_subscription(JointState,'/joint_states',self.on_wheels,qos_profile_sensor_data)]
        self.status_pub=self.create_publisher(String,'/auto_mapping/state',latched)
        self.marker_pub=self.create_publisher(MarkerArray,'/auto_mapping/frontiers',latched)
        self.mask_pub=self.create_publisher(OccupancyGrid,'/auto_mapping/boundary_mask',latched)
        self.info_pub=self.create_publisher(CostmapFilterInfo,'/auto_mapping/boundary_info',latched)
        self.heartbeat=self.create_publisher(Bool,'/central_patrol/heartbeat',10)
        self.enable=self.create_client(SetBool,'/exploration/set_enabled');self.cancel=self.create_client(CancelGoal,'/navigate_to_pose/_action/cancel_goal')
        self.serialize=self.create_client(SerializePoseGraph,'/slam_toolbox/serialize_map')
        self.planner=ActionClient(self,ComputePathToPose,'/compute_path_to_pose')
        transport=load_navigation_transport_type()
        raw_navigator=ActionClient(self,NavigateToPose,'/navigate_to_pose')
        self.navigator=transport(raw_navigator,task_id=self.task_id,
            make_goal_id=lambda:UUID(uuid=list(uuid.uuid4().bytes)),goal_bytes=_goal_bytes)
        self.control_services=[self.create_service(Trigger,'/auto_mapping/start',self.start),self.create_service(Trigger,'/auto_mapping/pause',self.pause),self.create_service(Trigger,'/auto_mapping/finish',self.finish),self.create_service(Trigger,'/auto_mapping/return_home',self.return_home)]
        self.last_disk_check=0.;self.disk_error='';self.last_publish=0.;self.timer=self.create_timer(.1,self.tick);self.publish_boundary();self.event('initialized',config=self.c)

    def event(self,name,**kw):self.log.write(json.dumps({'event':name,'wall_s':time.time(),'phase':self.phase,'task_id':self.task_id,'navigation_identity':self.navigator.report(),**kw})+'\n')
    def on_map(self,m):
        if m.header.frame_id!='map' or not m.info.width or len(m.data)!=m.info.width*m.info.height:return
        stamp=(m.header.stamp.sec,m.header.stamp.nanosec)
        if stamp!=self.last_map_stamp:self.map_observations+=1;self.last_map_stamp=stamp
        if len(m.data)>1000000:self.stop('Map exceeds one million cells; save partial before resource exhaustion','PARTIAL');return
        self.map=Grid(np.asarray(m.data,dtype=np.int16).reshape(m.info.height,m.info.width),m.info.resolution,(m.info.origin.position.x,m.info.origin.position.y));self.map_received=time.monotonic()
        if self.c['mode']=='rectangle':self.publish_boundary()
    def on_costmap(self,m):
        if m.header.frame_id!='map' or not m.info.width or len(m.data)!=m.info.width*m.info.height:return
        self.costmap=Grid(np.asarray(m.data,dtype=np.int16).reshape(m.info.height,m.info.width),m.info.resolution,(m.info.origin.position.x,m.info.origin.position.y));self.cost_received=time.monotonic()
    def on_supervisor(self,m):
        try:self.supervisor=json.loads(m.data);self.super_received=time.monotonic()
        except (ValueError,TypeError):pass
    def on_wheels(self,m):
        self.wheels=list(m.velocity);self.wheels_received=time.monotonic()
        self.stop_tracker.observe(self.wheels_received,m.header.stamp.sec*1000000000+m.header.stamp.nanosec,self.wheels)
        if self.session_started is not None and not self.motion_seen and any(abs(v)>.05 for v in self.wheels):
            self.motion_seen=True;self.event('first_wheel_motion',latency_s=time.monotonic()-self.session_started)
    def get_pose(self):
        t=self.tf.lookup_transform('map','base_footprint',Time());q=t.transform.rotation
        if time.time()-(t.header.stamp.sec+t.header.stamp.nanosec/1e9)>.7:raise RuntimeError('map/base TF stale')
        return [t.transform.translation.x,t.transform.translation.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
    def readiness(self):
        now=time.monotonic()
        if not self.supervisor or now-self.super_received>1.6:return 'Supervisor state missing/stale'
        if self.supervisor.get('ready_error'):return self.supervisor['ready_error']
        if not self.supervisor.get('external_navigation'):return 'Expected external-navigation safety supervisor'
        if self.get_node_names().count('room_mapper')!=1:return 'Expected exactly one room task manager'
        supervisors=[p for p in self.get_subscriptions_info_by_topic('/central_patrol/heartbeat') if p.node_name=='exploration_session']
        if len(supervisors)!=1:return 'Expected exactly one independent heartbeat supervisor'
        if now-self.map_received>6 or now-self.cost_received>3 or self.map is None or self.costmap is None:return 'Map/costmap missing/stale'
        if self.disk_error:return self.disk_error
        if self.wheels is None or len(self.wheels)!=4 or now-self.wheels_received>.5:return 'Wheel feedback missing/stale'
        self.stopped()
        try:self.pose=self.get_pose()
        except Exception as exc:return str(exc)
        if not permitted_center(*self.pose[:2],self.c,self.corner_entry_active):return 'Body outside permitted region'
        if self.corner_entry_active and not self.returning and not self.resume_return_only and permitted_center(*self.pose[:2],self.c,extra_pad=.05+.05/math.sqrt(2)):
            self.corner_entry_active=False;self.corner_entry_completed=True;self.publish_boundary();self.event('corner_entry_completed',pose=self.pose)
        return ''
    def stopped(self):
        return self.stop_tracker.stopped(time.monotonic())
    def execution_observation(self,*,activated):
        """Owning executor's current state; neither a motion grant nor a timer.

        Candidate assembly must supply the activation acknowledgement from its
        original Manager. Legacy main does not call this or change routing.
        """
        from .navigation_identity import load_mapping_execution_projector
        projector=load_mapping_execution_projector()
        ready=not self.readiness()
        if not activated:
            ready=ready and self.supervisor.get('enabled') is False and self.stopped() and self.map_observations>=3
        return projector(self.phase,task_id=self.task_id,navigation=self.navigator.control_observation(),
                         ready=bool(ready),activated=activated,after_save=getattr(self,'after_save','final'),
                         stop_cause=getattr(self,'stop_cause',None))
    def request_enable(self,enabled):
        if enabled and getattr(self,'_managed_execution',False) and not self._managed_activated:
            raise RuntimeError('Managed mapping activation required')
        if not self.enable.service_is_ready():raise RuntimeError('Supervisor control unavailable')
        return self.enable.call_async(SetBool.Request(data=enabled))
    def start(self,req,res):
        if getattr(self,'_managed_execution',False):
            res.success=False;res.message='Managed mapping starts only through its owning task';return res
        if self.phase=='WAITING_INPUTS':res.success=True;res.message='Automatic start already queued; monitor status';return res
        if self.phase!='PAUSED':res.success=False;res.message='Session must be PAUSED; terminal sessions require a new session';return res
        error=self.readiness()
        if error:res.success=False;res.message=error;return res
        if not self.stopped():res.success=False;res.message='Wait for one second of fresh four-wheel zero feedback';return res
        if self.map_observations<3:res.success=False;res.message='Waiting for three fresh map observations';return res
        if self.returning and self.return_state=='CANCELLED':self.returning=False;self.resume_return_only=True
        self.begin_start();res.success=True;res.message='Start requested; monitor /auto_mapping/state';return res
    def begin_start(self):
        if getattr(self,'_managed_execution',False) and not self._managed_activated:
            raise RuntimeError('Managed mapping activation required')
        if self.resume_return_only:
            self.resume_return_only=False;self.prepare_return();return
        self.pending=('enable',self.request_enable(True),time.monotonic()+5);self.phase='STARTING';self.reason='Enabling independent supervisor'
        if self.start_pose is None:self.start_pose=list(self.pose)
    def pause(self,req,res):
        if self.phase=='WAITING_INPUTS':self.phase='PAUSED';self.reason='Automatic start cancelled by operator';res.success=True;res.message=self.reason;return res
        if self.phase in ('DONE','FAULT','PARTIAL','SAVING'):res.success=False;res.message='Already stopped/finalizing';return res
        self.stop('operator_pause','PAUSED');res.success=True;res.message='Pausing and saving a partial checkpoint';return res
    def finish(self,req,res):
        if self.phase in ('DONE','FAULT','PARTIAL','SAVING'):res.success=False;res.message='Already stopped/finalizing';return res
        self.stop('operator_finish','PARTIAL');res.success=True;res.message='Stopping and saving partial result';return res
    def return_home(self,req,res):
        if getattr(self,'_managed_execution',False):
            res.success=False;res.message='Managed mapping return is owned by the task lifecycle';return res
        if self.phase in ('STOPPING','SAVING','STARTING','ARMING','FAULT') or self.returning:res.success=False;res.message='Busy, faulted, or already returning';return res
        error=self.readiness()
        if error:res.success=False;res.message=error;return res
        if self.start_pose is None:res.success=False;res.message='No recorded original start pose';return res
        self.conclude_mapping('operator_return',self.mapping_complete,force_return=True);res.success=True;res.message='Stopping exploration, saving, then returning safely';return res
    def conclude_mapping(self,reason,complete,force_return=False):
        self.mapping_complete=bool(complete);self.mapping_finish_reason=reason
        go_home=(self.c['auto_return_to_start'] or force_return) and self.start_pose is not None
        self.return_state='PENDING' if go_home else 'DISABLED'
        self.stop(reason,'PARTIAL' if go_home or not complete else 'DONE',after_save='return' if go_home else 'final')
    def prepare_return(self):
        if self.start_pose is None:self.return_failed('Original start pose unavailable');return
        self.returning=True;self.return_state='IN_PROGRESS';self.return_reason='';self.return_deadline=time.monotonic()+self.c['return_timeout_s'];self.return_attempts=0;self.return_next_plan=0.;self.goal=None;self.goal_handle=None
        self.return_targets=home_waypoints(self.pose,self.start_pose,self.c);self.return_leg=0
        if self.c.get('rectangle_anchor')=='start_corner':
            self.corner_entry_active=True;self.publish_boundary();self.event('return_start_patch_opened',home_pose=self.start_pose)
        self.event('return_started',home_pose=self.start_pose,waypoints=self.return_targets,timeout_s=self.c['return_timeout_s']);self.begin_start()
    def return_failed(self,reason):
        self.return_state='FAILED';self.return_reason=reason;self.stop('return_failed: '+reason,'PARTIAL')
    def stop(self,reason,terminal,resume=False,after_save=None):
        self.stop_started=time.monotonic();self.stop_tracker.reset()
        prior=self.pending
        send_future=prior[1] if prior and prior[0]=='nav_send' else None
        result_future=prior[1] if prior and prior[0]=='nav_result' else None
        goal_unknown=self.nav_submission_uncertain or bool(result_future is not None and self.goal_handle is None)
        self.event('stop_requested',reason=reason,terminal=terminal);self.reason=reason;self.stop_cause=terminal;self.resume_after_save=resume
        self.after_save=after_save or ('resume' if resume else 'final')
        if self.returning and terminal in ('FAULT','PAUSED'):
            self.return_state='FAILED' if terminal=='FAULT' else 'CANCELLED';self.return_reason=reason
        self.action_epoch+=1;self.phase='STOPPING';self.save_label=reason;self.pending=None;self.goal=None
        if self.worker:self.worker.cancel();self.worker=None
        pause_future=None
        try:
            if self.enable.service_is_ready():pause_future=self.request_enable(False)
        except Exception as exc:self.event('pause_request_failed',error=type(exc).__name__)
        try:
            if self.cancel.service_is_ready():self.cancel.call_async(CancelGoal.Request())
        except Exception as exc:self.event('cancel_all_request_failed',error=type(exc).__name__)
        self.stop_handoff=MappingStopHandoff(self.stop_started,pause_future,send_future,self.goal_handle,result_future,goal_unknown)
        self.stop_handoff.poll(time.monotonic(),self.supervisor,self.super_received)
    def publish_boundary(self):
        if self.c['mode']!='rectangle':return
        b=envelope(self.c);res=.05;margin=1.
        minx,miny=b[0]-margin,b[2]-margin;maxx,maxy=b[1]+margin,b[3]+margin
        if self.map is not None:
            minx=min(minx,self.map.origin[0]);miny=min(miny,self.map.origin[1]);maxx=max(maxx,self.map.origin[0]+self.map.data.shape[1]*self.map.resolution);maxy=max(maxy,self.map.origin[1]+self.map.data.shape[0]*self.map.resolution)
        origin=(math.floor(minx/res)*res,math.floor(miny/res)*res)
        width=math.ceil((maxx-origin[0])/res);height=math.ceil((maxy-origin[1])/res)
        signature=(width,height,origin,self.corner_entry_active)
        if getattr(self,'mask_signature',None)==signature:return
        self.mask_signature=signature
        rr,cc=np.indices((height,width));x=origin[0]+(cc+.5)*res;y=origin[1]+(rr+.5)*res
        allowed=permitted_space(x,y,self.c,self.corner_entry_active,extra_pad=res/math.sqrt(2)+planning_buffer(self.c))
        mask=OccupancyGrid();mask.header.frame_id='map';mask.header.stamp=self.get_clock().now().to_msg();mask.info.resolution=res;mask.info.width=width;mask.info.height=height;mask.info.origin.position.x=origin[0];mask.info.origin.position.y=origin[1];mask.info.origin.orientation.w=1.;mask.data=np.where(allowed,0,100).astype(np.int8).ravel().tolist();self.mask_pub.publish(mask)
        info=CostmapFilterInfo();info.header=mask.header;info.type=0;info.base=0.;info.multiplier=1.;info.filter_mask_topic='/auto_mapping/boundary_mask';self.info_pub.publish(info)
    def publish_markers(self,candidates):
        msg=MarkerArray();delete=Marker();delete.action=Marker.DELETEALL;msg.markers.append(delete)
        for i,p in enumerate(candidates[:20]):
            m=Marker();m.header.frame_id='map';m.header.stamp=self.get_clock().now().to_msg();m.ns='frontier_approaches';m.id=i;m.type=Marker.SPHERE;m.action=Marker.ADD;m.pose.position.x=p['x'];m.pose.position.y=p['y'];m.pose.orientation.w=1.;m.scale.x=m.scale.y=m.scale.z=.13;m.color.g=1.;m.color.a=.9;msg.markers.append(m)
        self.marker_pub.publish(msg)
    def begin_plan(self,goal,role='exploration'):
        q=ComputePathToPose.Goal();q.planner_id='GridBased';q.use_start=False;q.goal=self.pose_msg(goal)
        self.goal=goal;self.goal_role=role;self.pending=('plan_send',self.planner.send_goal_async(q),time.monotonic()+8);self.phase='RETURN_PLANNING' if role=='return' else 'PLANNING';self.event('candidate',goal=goal,role=role)
    def pose_msg(self,g):
        p=PoseStamped();p.header.frame_id='map';p.header.stamp=self.get_clock().now().to_msg();p.pose.position.x=g['x'];p.pose.position.y=g['y'];p.pose.orientation.z=math.sin(g['yaw']/2);p.pose.orientation.w=math.cos(g['yaw']/2);return p
    def late_goal_guard(self,future,epoch):
        # A response may arrive after pause/fault; cancel that newly accepted goal.
        try:
            h=future.result()
            if h and h.accepted and (epoch!=self.action_epoch or self.phase not in ('NAVIGATING','RETURNING')):h.cancel_goal_async()
        except Exception:pass
    def failed_goal(self,reason):
        if self.goal_role=='return':
            self.event('return_retry_scheduled',reason=reason,attempt=self.return_attempts);self.goal=None;self.goal_handle=None
            if self.return_attempts>=self.c['return_max_attempts']:self.return_failed(reason);return
            self.phase='RETURN_PLANNING';self.return_next_plan=time.monotonic()+self.c['return_retry_delay_s'];self.reason='Return blocked; waiting before replanning';return
        if self.goal:self.retry.fail(self.goal,time.monotonic(),reason)
        self.event('goal_retry_scheduled',goal=self.goal,reason=reason);self.goal=None;self.goal_handle=None;self.phase='EXPLORING';self.next_plan=time.monotonic()
    def pending_tick(self):
        if not self.pending:return
        kind,f,deadline=self.pending
        if not f.done():
            if time.monotonic()>deadline:self.stop('Action/service response timeout: '+kind,'FAULT')
            return
        self.pending=None
        if kind=='nav_send':self.nav_submission_uncertain=True
        try:
            result=f.result()
            if kind=='enable':
                if result is None or not result.success:raise RuntimeError(result.message if result else 'no enable response')
                if self.session_started is None:self.session_started=time.monotonic();self.last_checkpoint=time.monotonic();self.last_progress=time.monotonic()
                self.phase='ARMING';self.arming_deadline=time.monotonic()+3;self.reason='Waiting for enabled supervisor state';self.event('return_enabled' if self.returning else 'exploration_started',start_pose=self.start_pose)
            elif kind=='plan_send':
                if not result or not result.accepted:self.failed_goal('Planner rejected candidate');return
                self.pending=('plan_result',result.get_result_async(),time.monotonic()+15)
            elif kind=='plan_result':
                if not result or result.status!=4:self.failed_goal('No path to candidate');return
                points=[(p.pose.position.x,p.pose.position.y) for p in result.result.path.poses]
                valid,why=check_path(points,self.map,self.c,self.corner_entry_active)
                if not valid:self.failed_goal(why);return
                nav_target=dict(self.goal) if self.goal_role=='return' else approach_goal(points,self.goal)
                self.navigation_target=nav_target
                q=NavigateToPose.Goal();q.pose=self.pose_msg(nav_target);self.action_epoch+=1;epoch=self.action_epoch
                self.phase='RETURNING' if self.goal_role=='return' else 'NAVIGATING';self.goal_started=time.monotonic()
                self.nav_submission_uncertain=True
                future=self.navigator.send_goal_async(q);self.pending=('nav_send',future,time.monotonic()+8);self.nav_submission_uncertain=False
                future.add_done_callback(lambda f,e=epoch:self.late_goal_guard(f,e));self.event('path_checked',goal=self.goal,role=self.goal_role,path_length_m=sum(math.dist(a,b) for a,b in zip(points,points[1:])))
            elif kind=='nav_send':
                if result is None:raise RuntimeError('Navigator acceptance response missing')
                if not result.accepted:
                    self.nav_submission_uncertain=False;self.failed_goal('Navigator rejected candidate');return
                self.goal_handle=result;self.nav_submission_uncertain=False
                self.pending=('nav_result',result.get_result_async(),self.return_deadline if self.goal_role=='return' else time.monotonic()+self.c['goal_timeout_s'])
            elif kind=='nav_result':
                if result is None or type(result.status) is not int or result.status not in (4,5,6):raise RuntimeError('Navigator result not terminal')
                if result and result.status==4:
                    self.goal_handle=None
                    if self.goal_role=='return':self.phase='RETURN_VERIFY';self.reason='Verifying home pose and fresh four-wheel zero';self.verify_deadline=min(self.return_deadline,time.monotonic()+8);self.stop_tracker.reset();self.event('return_navigation_succeeded');return
                    if self.navigation_target:self.reached.remember(self.navigation_target)
                    self.event('goal_reached',goal=self.goal,visited_viewpoint=self.navigation_target);self.retry.success(self.goal);self.last_progress=time.monotonic();self.goal=None;self.goal_handle=None;self.phase='EXPLORING';self.next_plan=time.monotonic()+self.c['plan_period_s']
                else:self.failed_goal('Navigation blocked/failed; retry after cooldown')
        except Exception as exc:self.stop('Action failure: '+str(exc),'FAULT')
    def begin_save(self):
        if not self.serialize.service_is_ready():self.phase='FAULT';self.reason='Stopped, but graph-save service unavailable';self.write_result(False);return
        self.saved_count+=1;self.prefix=self.folder/f'map_{self.saved_count:03d}';q=SerializePoseGraph.Request();q.filename=str(self.prefix)
        self.save_pose_fresh=True
        try:self.save_pose=list(self.get_pose())
        except Exception:self.save_pose=list(self.pose) if self.pose else None;self.save_pose_fresh=False
        self.save_pending=self.serialize.call_async(q);self.save_started=time.monotonic();self.phase='SAVING';self.event('saving',prefix=str(self.prefix),reason=self.save_label)
    def save_grid(self,prefix):
        with Path(str(prefix)+'_save.log').open('w') as out:
            p=subprocess.run(['ros2','run','nav2_map_server','map_saver_cli','-f',str(prefix),'--ros-args','-p','map_subscribe_transient_local:=true','-p','save_map_timeout:=8.0'],stdout=out,stderr=subprocess.STDOUT,timeout=25)
        if p.returncode:raise RuntimeError('Map saver failed; serialized graph retained')
        files={}
        for ext in ['.yaml','.pgm','.posegraph','.data']:
            p=Path(str(prefix)+ext);content=p.read_bytes();files[ext]={'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()}
        return files
    def save_tick(self):
        if self.save_pending:
            if not self.save_pending.done():
                if time.monotonic()-self.save_started>30:self.phase='FAULT';self.reason='Graph save timed out; stopped';self.write_result(False)
                return
            f=self.save_pending;self.save_pending=None
            try:reply=f.result()
            except Exception as exc:self.phase='FAULT';self.reason='Graph serialization error: '+str(exc);self.write_result(False);return
            if reply is None or reply.result!=0:self.phase='FAULT';self.reason='Graph serialization failed; stopped';self.write_result(False);return
            self.save_future=self.pool.submit(self.save_grid,self.prefix)
        if self.save_future and self.save_future.done():
            try:
                files=self.save_future.result();self.save_future=None
                if self.after_save=='resume' and self.session_started and time.monotonic()-self.session_started>=self.c['max_duration_s']:
                    self.stop_cause='PARTIAL';self.reason=self.save_label=self.mapping_finish_reason='exploration_time_limit';self.mapping_complete=False
                    self.after_save='return' if self.c['auto_return_to_start'] else 'final';self.return_state='PENDING' if self.after_save=='return' else 'DISABLED'
                saved={'visited_viewpoints':self.reached.rows,'corner_entry_completed':self.corner_entry_completed,'pose_fresh_at_save':self.save_pose_fresh,'map_prefix':str(self.prefix),'last_pose':self.save_pose,'start_pose':self.start_pose,'mode':self.c['mode'],'rectangle':self.c['rectangle'] if self.c['mode']=='rectangle' else None,'reason':self.save_label,'terminal_state':self.stop_cause,'files':files,'config':self.c,'session_directory':str(self.folder),'pose_is_estimate':True,'independent_reload_test_passed':False,**self.mission_fields()}
                dest=self.folder/'latest_saved.json';self.atomic_json(dest,saved);base=Path.home()/'rosdemo_checkpoints';base.mkdir(exist_ok=True);self.atomic_json(base/'latest_room_mapping.json',saved);self.last_save=saved;self.last_checkpoint=time.monotonic();self.event('saved',prefix=str(self.prefix),terminal=self.stop_cause)
                if self.after_save=='return':
                    error=self.readiness()
                    if error:self.return_state='FAILED';self.return_reason=error;self.phase='FAULT';self.reason='Return not started: '+error;self.write_result(True)
                    else:self.prepare_return()
                elif self.after_save=='resume' and not self.readiness() and time.monotonic()-self.session_started<self.c['max_duration_s']:
                    self.phase='PAUSED';self.begin_start()
                else:self.phase=self.stop_cause;self.write_result(True)
            except Exception as exc:self.save_future=None;self.phase='FAULT';self.reason='Save failed: '+str(exc);self.event('save_failed',reason=self.reason);self.write_result(False)
    @staticmethod
    def atomic_json(dest,value):
        tmp=dest.with_suffix(dest.suffix+'.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.replace(dest)
    def write_result(self,saved):
        handoff=self.stop_handoff.poll(time.monotonic(),self.supervisor,self.super_received) if self.stop_handoff else {'verified':False,'reason':'handoff_not_started'}
        wheel_evidence=self.stop_tracker.evidence(time.monotonic())
        self.persist_mapping_result({'state':self.phase,'reason':self.reason,'task_id':self.task_id,'navigation_identity':self.navigator.report(),'stopped_verified':wheel_evidence['verified'],'wheel_stop_evidence':wheel_evidence,'handoff_verified':handoff['verified'],'handoff_evidence':handoff,'saved':saved,'last_save':self.last_save,'unreachable_targets':self.retry.rows,'visited_viewpoints':self.reached.rows,'exploration_analysis':self.analysis,'elapsed_s':time.monotonic()-self.session_started if self.session_started else 0,'complete_means':'fresh safe map, stable absence of significant frontiers and unresolved targets; successful home return when enabled; not 100% visibility','start_pose':self.start_pose,**self.mission_fields()})
    def mission_fields(self):
        return {'state_schema_version':2,'task_id':self.task_id,'navigation_identity':self.navigator.report(),'mapping_complete':self.mapping_complete,'mapping_finish_reason':self.mapping_finish_reason,'return_state':self.return_state,'return_reason':self.return_reason,'return_patch_active_at_save':self.corner_entry_active and self.returning}
    def persist_mapping_result(self,value):
        # The managed executor adds its cleanup/error envelope only after its
        # own teardown. Preserve the original mapper evidence independently.
        managed=getattr(self,'_managed_execution',False)
        self.atomic_json(self.folder/('mapping_result.json' if managed else 'result.json'),value)
        self.final_mapping_result=value
    def return_tick(self,now):
        if self.phase=='RETURN_VERIFY':
            target=self.return_targets[self.return_leg]
            if self.stopped() and pose_near(self.pose,target,self.c['return_xy_tolerance_m'],self.c['return_yaw_tolerance_rad']):
                if self.return_leg<len(self.return_targets)-1:
                    self.event('return_staging_verified',pose=self.pose);self.return_leg+=1;self.return_attempts=0;self.phase='RETURN_PLANNING';self.return_next_plan=now;return
                self.return_state='SUCCEEDED';self.return_reason='Home pose and fresh four-wheel zero verified';self.event('return_verified',pose=self.pose,home_pose=self.start_pose)
                self.stop('returned_to_start','DONE' if self.mapping_complete else 'PARTIAL');return
            if now>=self.verify_deadline:
                if not self.stopped():self.stop('Return stop not verified','FAULT')
                else:self.failed_goal('Navigator success did not meet home position/heading tolerance')
            return
        if self.phase!='RETURN_PLANNING' or self.pending or now<self.return_next_plan:return
        target=self.return_targets[self.return_leg]
        if pose_near(self.pose,target,self.c['return_xy_tolerance_m'],self.c['return_yaw_tolerance_rad']) and self.stopped():
            self.phase='RETURN_VERIFY';self.verify_deadline=min(self.return_deadline,now+8);return
        if not self.planner.server_is_ready() or not self.navigator.server_is_ready():self.reason='Waiting for return planner/navigator';return
        self.return_attempts+=1;self.reason='Planning checked route to original start';self.begin_plan(dict(zip(('x','y','yaw'),target)),role='return')
    def tick(self):
        now=time.monotonic();self.heartbeat.publish(Bool(data=True))
        if now-self.last_disk_check>10:
            self.disk_error='Insufficient disk space for reliable checkpoint (<1GB free)' if shutil.disk_usage(self.folder).free<1024**3 else '';self.last_disk_check=now
        if now-self.last_publish>=1:
            state_key=(self.phase,self.reason)
            if getattr(self,'last_state_key',None)!=state_key:self.get_logger().info(self.phase+': '+self.reason);self.last_state_key=state_key
            self.status_pub.publish(String(data=json.dumps({'state':self.phase,'reason':self.reason,'elapsed_s':now-self.session_started if self.session_started else 0.,'max_duration_s':self.c['max_duration_s'],'return_timeout_s':self.c['return_timeout_s'],'return_remaining_s':max(0.,self.return_deadline-now) if self.returning and self.return_deadline else None,'mode':self.c['mode'],'bounds':envelope(self.c),'rectangle':self.c['rectangle'] if self.c['mode']=='rectangle' else None,'corner_entry_active':self.corner_entry_active,'corner_entry_completed':self.corner_entry_completed,'goal':self.goal,'frontier_components':self.analysis.get('frontier_components') if self.analysis else None,'failed_target_count':len(self.retry.rows),'visited_viewpoint_count':len(self.reached.rows),'last_saved_prefix':self.last_save['map_prefix'] if self.last_save else None,'session_directory':str(self.folder),'start_pose':self.start_pose,'map_observations':self.map_observations,**self.mission_fields()})));self.last_publish=now
        self.stopped()
        try:self.pose=self.get_pose()
        except Exception:pass
        if self.phase=='WAITING_INPUTS':
            error=self.readiness()
            stationary=self.stopped()
            ready=self.startup_stability.update(now,not error and self.map_observations>=3 and stationary)
            self.reason=error or ('Waiting for three fresh map observations' if self.map_observations<3 else 'Waiting for one second of fresh four-wheel zero' if not stationary else f'Waiting for {self.c["startup_ready_stable_s"]:g} continuous seconds of healthy startup inputs')
            if ready:self.begin_start()
            elif now-self.startup_requested>=self.c['startup_timeout_s']:
                self.phase='FAULT';self.reason='Startup inputs timeout: '+self.reason;self.event('startup_failed',reason=self.reason);self.write_result(False)
            return
        if self.phase=='STOPPING':
            handoff=self.stop_handoff.poll(now,self.supervisor,self.super_received)
            if self.stopped() and handoff['verified']:self.begin_save()
            elif now-self.stop_started>10:self.phase='FAULT';self.reason='Stop or navigation handoff not verified; do not save pose or resume';self.write_result(False)
            return
        if self.phase=='SAVING':self.save_tick();return
        if self.phase in ('PAUSED','DONE','FAULT','PARTIAL'):return
        error=self.readiness()
        if error:self.stop(error,'FAULT');return
        if self.returning:
            if now>=self.return_deadline:self.return_failed('return_time_limit');return
        elif self.session_started and now-self.session_started>=self.c['max_duration_s']:
            self.conclude_mapping('exploration_time_limit',False);return
        if self.phase not in ('STARTING','ARMING') and not self.supervisor.get('enabled',False):self.stop('Independent supervisor paused: '+self.supervisor.get('reason',''),'FAULT');return
        if self.pending and self.pending[0]=='nav_result' and now>self.pending[2]:
            if self.goal_handle:self.goal_handle.cancel_goal_async()
            self.pending=None
            if self.returning:self.return_failed('return_time_limit')
            else:self.conclude_mapping('goal_progress_deadline',False)
            return
        self.pending_tick()
        if self.phase=='ARMING':
            if self.supervisor.get('enabled',False):self.phase='RETURN_PLANNING' if self.returning else 'EXPLORING';self.reason='Returning to original start' if self.returning else 'Selecting unknown-space frontiers'
            elif now>self.arming_deadline:self.stop('Supervisor enable state not confirmed','FAULT')
            return
        if self.returning:
            self.return_tick(now);return
        if self.phase not in ('EXPLORING','PLANNING','NAVIGATING'):return
        if not self.motion_seen and self.session_started and now-self.session_started>=self.c['startup_motion_timeout_s']:
            self.conclude_mapping('no_safe_start_route_or_no_motion',False);return
        if self.phase!='EXPLORING':return
        if now-self.last_checkpoint>=self.c['checkpoint_interval_s']:self.stop('periodic_checkpoint','PAUSED',resume=True);return
        if self.worker:
            if not self.worker.done():return
            try:self.analysis=self.worker.result();self.worker=None
            except Exception as exc:self.worker=None;self.stop('Frontier analysis failed: '+str(exc),'FAULT');return
            a=self.analysis;self.retry.reconcile(a['frontier_locations']);self.reached.reconcile(a['frontier_locations']);self.publish_markers(a['candidates']);self.event('frontiers',**{k:v for k,v in a.items() if k!='candidates'})
            if a['known_area_m2']>self.last_area+.2:self.last_progress=now
            self.last_area=max(self.last_area,a['known_area_m2'])
            if self.complete.update(now,a['frontier_components'],len(self.retry.rows),a['known_area_m2'],healthy=a['start_safe'] and a['known_area_m2']>0):self.conclude_mapping('reachable_frontiers_exhausted_stable',True);return
            choices=selectable_frontiers(a['candidates'],self.pose,self.reached,self.retry,now,self.goal_xy_tolerance,self.goal_yaw_tolerance)
            self.event('frontier_selection',eligible_count=len(choices),visited_viewpoint_count=len(self.reached.rows),skipped_count=len(a['candidates'])-len(choices))
            if choices and self.planner.server_is_ready() and self.navigator.server_is_ready():self.blocked_since=None;self.begin_plan(choices[0]);return
            if not a['start_safe'] or a['frontier_components'] or self.retry.rows:
                if self.blocked_since is None:self.blocked_since=now
                self.reason=f'No eligible exploration target; return decision in {max(0.,self.c["blocked_timeout_s"]-(now-self.blocked_since)):.0f}s'
                if now-self.blocked_since>=self.c['blocked_timeout_s']:self.conclude_mapping('unreachable_or_persistently_blocked',False);return
            else:self.blocked_since=None;self.reason='Confirming stable completion'
            self.next_plan=now+self.c['plan_period_s']
        if now>=self.next_plan and self.worker is None:
            self.worker=self.pool.submit(frontier_candidates,self.map,self.costmap,list(self.pose),self.c,self.corner_entry_active,[dict(v) for v in self.reached.rows],self.goal_xy_tolerance,self.goal_yaw_tolerance,[dict(v) for v in self.retry.rows],now);self.next_plan=now+self.c['plan_period_s']


def main(args=None):
    if 'ROSDEMO_EXECUTOR_HEALTH_FD' in os.environ:
        raise RuntimeError('Inherited task control requires room_mapper_managed, not the legacy mapper')
    rclpy.init(args=args);n=RoomMapper()
    try:rclpy.spin(n)
    except (KeyboardInterrupt,rclpy.executors.ExternalShutdownException):pass
    finally:
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        if rclpy.ok():
            if n.enable.service_is_ready():n.request_enable(False)
            if n.cancel.service_is_ready():n.cancel.call_async(CancelGoal.Request())
            end=time.monotonic()+.5
            while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.05)
        n.pool.shutdown(wait=False,cancel_futures=True);n.navigator.destroy();n.planner.destroy();n.log.close();n.destroy_node();rclpy.try_shutdown()
