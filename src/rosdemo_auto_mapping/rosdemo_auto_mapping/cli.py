"""Room CLI: run explores, launch pauses for inspection, localize loads a saved map."""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,math,os,re,subprocess,sys,time
import yaml
from ament_index_python.packages import get_package_share_directory
from .core import validate_config,envelope,pose_near,configure_planning_clearance

BASE=Path.home()/'rosdemo_room_sessions'

def check_live_session(p):
    if not p.is_file():return False
    try:
        v=json.loads(p.read_text());pid=v['pid'];expected=v['start_ticks'];s=Path('/proc',str(pid),'stat').read_text();fields=s[s.rfind(')')+2:].split();return fields[0]!='Z' and fields[19]==expected
    except (OSError,KeyError,ValueError,IndexError):return False

def load_session(value):
    if value=='latest':return Path((BASE/'latest_session.txt').read_text().strip())
    return Path(value).expanduser().resolve()

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='op',required=True)
    l=sub.add_parser('launch',aliases=['run']);l.add_argument('--name');l.add_argument('--mode',choices=['room','rectangle']);l.add_argument('--bounds',nargs=4,type=float,metavar=('XMIN','XMAX','YMIN','YMAX'));l.add_argument('--forward',type=float,help='Corner rectangle: metres forward from initial heading; pair with --right');l.add_argument('--right',type=float,help='Corner rectangle: metres right of initial heading; pair with --forward');l.add_argument('--minutes',type=float,help='Maximum exploration minutes; finishes early when mapped');l.add_argument('--config',type=Path);l.add_argument('--real',action='store_true');l.add_argument('--resume',type=Path);l.add_argument('--initial-pose',nargs=3,type=float);l.add_argument('--same-pose',action='store_true');l.add_argument('--autostart',action='store_true',help='Queue start until inputs are ready (implicit for run)')
    l.add_argument('--left',type=float,help='Optional metres left of the start heading; use with --forward and --right; default 0')
    returns=l.add_mutually_exclusive_group();returns.add_argument('--return-to-start',dest='return_to_start',action='store_true');returns.add_argument('--no-return',dest='return_to_start',action='store_false');l.set_defaults(return_to_start=None)
    for op in ['start','pause','finish','status','return-home']:sub.add_parser(op)
    s=sub.add_parser('saved');s.add_argument('--session',default='latest')
    loc=sub.add_parser('localize',help='Load a saved map for stationary localization; no navigation or motion input')
    loc.add_argument('--saved',type=Path,default=Path.home()/'rosdemo_checkpoints/latest_room_mapping.json');loc.add_argument('--name')
    where=loc.add_mutually_exclusive_group(required=True);where.add_argument('--same-pose',action='store_true');where.add_argument('--initial-pose',nargs=3,type=float,metavar=('X','Y','YAW'))
    a=p.parse_args();BASE.mkdir(exist_ok=True)
    if a.op=='saved':
        folder=load_session(a.session);print((folder/'latest_saved.json').read_text());return
    if a.op in ['start','pause','finish','status','return-home']:control(a.op);return
    if a.op=='localize':
        from .saved_localization import launch_localization
        launch_localization(a,BASE);return
    # One inherited file lock covers the launch process and its children.
    lock=(BASE/'launch.lock').open('a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise RuntimeError('Another room session is running; pause/finish and close its launch first')
    share=Path(get_package_share_directory('rosdemo_auto_mapping'));old=Path(get_package_share_directory('rosdemo_exploration'))
    config=validate_config(yaml.safe_load((a.config or share/'config/room.yaml').read_text()))
    corner=a.forward is not None or a.right is not None or a.left is not None
    if corner and (a.forward is None or a.right is None or a.bounds is not None or a.mode=='room'):raise ValueError('--forward and --right must be paired, without --bounds or --mode room')
    if a.mode:config['mode']=a.mode
    if a.mode=='room':config['rectangle_anchor']='map'
    if a.bounds:config.update(rectangle=a.bounds,mode='rectangle',rectangle_anchor='map')
    if corner:config.update(rectangle=[0.,a.forward,-a.right,a.left if a.left is not None else 0.],mode='rectangle',rectangle_anchor='start_corner')
    if a.minutes is not None:config['max_duration_s']=a.minutes*60
    if a.return_to_start is not None:config['auto_return_to_start']=a.return_to_start
    elif a.op=='run':config['auto_return_to_start']=True
    validate_config(config)
    name=a.name or datetime.datetime.now().strftime('room_%Y%m%d_%H%M%S')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):raise ValueError('Session name: letters, numbers, underscores or hyphens, max 80 characters')
    folder=BASE/name
    if folder.exists():raise RuntimeError('Session already exists; use a NEW name, old maps will not be overwritten')
    folder.mkdir()
    mapper=yaml.safe_load((old/'config/mapper_exploration.yaml').read_text());params=mapper['slam_toolbox']['ros__parameters'];params['resolution']=config['resolution_m']
    # Fresh scans, not synthetic free cells or reduced occupancy confidence.
    # Retain the original min_pass_through/occupancy_threshold and all motion
    # safety gates; permit bounded-rate observation while the robot is stopped.
    params.update(minimum_travel_distance=0.0,minimum_time_interval=1.0/config['stationary_mapping_hz'])
    # Keep the experimental history-clearing renderer disabled for ordinary
    # room missions until its complete acceptance is finished.
    params['occupancy_temporal_clearing']=False
    for key in ['map_file_name','map_start_pose','map_start_at_dock']:params.pop(key,None)
    visited_viewpoints=[];corner_entry_completed=False;original_start_pose=None;resume_stage='mapping';resume_mapping_complete=False;resume_mapping_finish_reason=None;depart_from_home=False
    if a.resume:
        if a.initial_pose is not None and (a.op=='run' or a.autostart):raise ValueError('Use launch without autostart to verify a changed initial pose in RViz, then start explicitly')
        saved=json.loads(a.resume.expanduser().read_text());prefix=saved['map_prefix'];visited_viewpoints=saved.get('visited_viewpoints',[])
        for ext in ['.yaml','.pgm','.posegraph','.data']:
            f=Path(prefix+ext);assert f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest()==saved['files'][ext]['sha256'],'Saved map missing/changed: '+str(f)
        if not a.same_pose and a.initial_pose is None:raise ValueError('Resume requires confirmed --same-pose or explicit --initial-pose x y yaw')
        if a.same_pose and a.initial_pose is not None:raise ValueError('Choose only one initial-pose method')
        if a.same_pose and (not saved.get('pose_fresh_at_save',False) or saved.get('last_pose') is None):raise ValueError('Saved stopped pose was not fresh; explicit initial pose and visual relocalization required')
        pose=a.initial_pose if a.initial_pose is not None else saved['last_pose']
        if not all(math.isfinite(x) for x in pose):raise ValueError('Initial pose must be finite')
        if config['mode']!=saved['config']['mode'] or (config['mode']=='rectangle' and (config['rectangle']!=saved['config']['rectangle'] or config.get('rectangle_anchor','map')!=saved['config'].get('rectangle_anchor','map'))):raise ValueError('Resume must retain the original map-frame region config; supply its room.yaml')
        if any(config.get(k,0.)!=saved['config'].get(k,0.) for k in ('boundary_overrun_m','planning_boundary_buffer_m')):raise ValueError('Resume must retain saved boundary buffers; supply its room.yaml')
        corner_entry_completed=bool(saved.get('corner_entry_completed',False))
        original_start_pose=saved.get('start_pose')
        if original_start_pose is not None and (len(original_start_pose)!=3 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in original_start_pose)):raise ValueError('Saved start pose is invalid')
        if config['auto_return_to_start'] and original_start_pose is None:raise ValueError('Saved map lacks a recorded original start pose; use --no-return for manual recovery')
        if saved.get('return_state') in ('PENDING','IN_PROGRESS','FAILED','CANCELLED') and saved.get('mapping_finish_reason'):
            resume_stage='return';resume_mapping_complete=bool(saved.get('mapping_complete',False));resume_mapping_finish_reason=saved['mapping_finish_reason']
        depart_from_home=saved.get('return_state')=='SUCCEEDED' and pose_near(pose,original_start_pose,config['return_xy_tolerance_m'],config['return_yaw_tolerance_rad'])
        params.update(map_file_name=prefix,map_start_pose=pose,map_start_at_dock=False)
    elif a.same_pose or a.initial_pose:raise ValueError('Initial pose options require --resume saved_metadata.json')
    nav=configure_planning_clearance(yaml.safe_load((old/'config/nav2_exploration.yaml').read_text()),config);nav['controller_server']['ros__parameters']['FollowPath']['desired_linear_vel']=config['linear_speed_m_s'];nav['controller_server']['ros__parameters']['FollowPath']['rotate_to_heading_angular_vel']=config['angular_speed_rad_s']
    smooth=nav['velocity_smoother']['ros__parameters'];smooth['max_velocity'][0]=config['linear_speed_m_s'];smooth['max_velocity'][2]=config['angular_speed_rad_s'];smooth['min_velocity'][2]=-config['angular_speed_rad_s']
    if config['mode']=='rectangle':
        for name in ['global_costmap','local_costmap']:
            v=nav[name][name]['ros__parameters'];v['filters']=['room_keepout'];v['room_keepout']={'plugin':'nav2_costmap_2d::KeepoutFilter','enabled':True,'filter_info_topic':'/auto_mapping/boundary_info','transform_tolerance':.2}
    (folder/'room.yaml').write_text(yaml.safe_dump(config,sort_keys=False));(folder/'mapper.yaml').write_text(yaml.safe_dump(mapper,sort_keys=False));(folder/'nav2.yaml').write_text(yaml.safe_dump(nav,sort_keys=False))
    metadata={'session_directory':str(folder),'real_output':a.real,'starts_paused':True,'fresh_map':not bool(a.resume),'resume_source':str(a.resume) if a.resume else None,'bounds':envelope(config),'rectangle':config['rectangle'] if config['mode']=='rectangle' else None,'rectangle_anchor':config.get('rectangle_anchor','map'),'corner_entry_completed':corner_entry_completed,'user_coordinates':'right=X, forward=Y; ROS x=Y, y=-X','software_versions':subprocess.run(['dpkg-query','-W','-f=${Package} ${Version}\n','ros-humble-nav2-bringup','ros-humble-robot-localization','ros-humble-slam-toolbox'],capture_output=True,text=True).stdout}
    metadata.update(visited_viewpoints=visited_viewpoints,autostart=a.op=='run' or a.autostart,starts_paused=not(a.op=='run' or a.autostart),original_start_pose=original_start_pose,resume_stage=resume_stage,resume_mapping_complete=resume_mapping_complete,resume_mapping_finish_reason=resume_mapping_finish_reason,depart_from_home=depart_from_home)
    metadata['dds_publication_mode']='ASYNCHRONOUS';metadata['dds_publication_mode_is_candidate']=True
    (folder/'session.json').write_text(json.dumps(metadata,indent=2)+'\n')
    code=Path(__file__).parent
    (folder/'software_manifest.json').write_text(json.dumps({str(q):hashlib.sha256(q.read_bytes()).hexdigest() for q in code.glob('*.py')},indent=2)+'\n')
    (BASE/'latest_session.txt').write_text(str(folder)+'\n');profile=Path(get_package_share_directory('rosdemo_navigation'))/'config/fastdds_udp.xml';os.environ.update(ROS_DOMAIN_ID='0',ROS_LOCALHOST_ONLY='0',RMW_IMPLEMENTATION='rmw_fastrtps_cpp',FASTRTPS_DEFAULT_PROFILES_FILE=str(profile),RMW_FASTRTPS_PUBLICATION_MODE='ASYNCHRONOUS',RMW_FASTRTPS_USE_QOS_FROM_XML='0');os.environ.pop('FASTDDS_DEFAULT_PROFILES_FILE',None)
    print('Session:',folder,'\n'+('Automatic start queued: starts when sensors, TF and safety gates are ready.' if metadata['autostart'] else 'Starts PAUSED. Use room_mapping.sh start when ready.'),flush=True)
    cmd=['ros2','launch','rosdemo_auto_mapping','room.launch.py','session_directory:='+str(folder),'enable_motion:='+str(a.real).lower()]
    # Ignore SIGINT in tee so it drains final shutdown output until the producer closes.
    # The foreground ROS launch and its children still receive terminal Ctrl+C.
    os.set_inheritable(lock.fileno(),True);os.environ['ROOM_SESSION_LOG']=str(folder/'runtime.log')
    os.execvp('bash',['bash','-o','pipefail','-c','"$@" 2>&1 | tee -i -- "$ROOM_SESSION_LOG"','room-launch',*cmd])


def control(op):
    import rclpy
    from std_srvs.srv import Trigger
    from std_msgs.msg import String
    from rclpy.qos import QoSProfile,DurabilityPolicy
    rclpy.init(args=[]);n=rclpy.create_node('room_mapping_cli')
    try:
        if op=='status':
            rows=[];sub=n.create_subscription(String,'/auto_mapping/state',lambda m:rows.append(json.loads(m.data)),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL));end=time.monotonic()+5
            while not rows and time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.1)
            if not rows:raise RuntimeError('Room mapping node not running/discovered')
            print(json.dumps(rows[-1],indent=2,ensure_ascii=False));return
        c=n.create_client(Trigger,'/auto_mapping/'+op.replace('-','_'))
        if not c.wait_for_service(timeout_sec=5):raise RuntimeError('Room mapping control service not available')
        f=c.call_async(Trigger.Request());rclpy.spin_until_future_complete(n,f,timeout_sec=6)
        if not f.done() or f.result() is None:raise RuntimeError('Control request timed out; inspect status before retrying')
        print(json.dumps({'success':f.result().success,'message':f.result().message},ensure_ascii=False))
        if not f.result().success:raise SystemExit(1)
    finally:n.destroy_node();rclpy.try_shutdown()
