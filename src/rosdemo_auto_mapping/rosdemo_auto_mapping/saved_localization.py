"""Explicit saved-room localization; no task manager, Nav2 or velocity outlet."""
from pathlib import Path
import datetime,fcntl,json,os,re
import yaml
from ament_index_python.packages import get_package_share_directory
from .saved_evidence import load_saved_metadata,verify_map_files,resume_pose


def verify_saved(source,same_pose,initial_pose):
    saved=load_saved_metadata(source);verify_map_files(saved)
    return saved,resume_pose(saved,same_pose,initial_pose)


def launch_localization(args,base):
    saved,pose=verify_saved(args.saved,args.same_pose,args.initial_pose)
    lock=(base/'launch.lock').open('a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise RuntimeError('Close the active room mapping/localization session first')
    source=Path(saved['session_directory'])/'mapper.yaml'
    config=yaml.safe_load(source.read_text());params=config['slam_toolbox']['ros__parameters']
    if any(params.get(k)!=v for k,v in {'map_frame':'map','odom_frame':'odom','base_frame':'base_footprint','scan_topic':'/scan','use_sim_time':False}.items()):raise ValueError('Saved SLAM frames/clock do not match the deployed robot')
    params.update(mode='localization',map_file_name=saved['map_prefix'],map_start_pose=pose,map_start_at_dock=False,minimum_travel_distance=0.0,minimum_time_interval=.5)
    root=base/'localization_runs';root.mkdir(exist_ok=True)
    name=args.name or datetime.datetime.now().strftime('localize_%Y%m%d_%H%M%S')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):raise ValueError('Invalid localization session name')
    folder=root/name
    if folder.exists():raise RuntimeError('Localization session already exists; choose a new name')
    folder.mkdir();(folder/'localization.yaml').write_text(yaml.safe_dump(config,sort_keys=False))
    metadata={'operation':'saved_room_localization','saved_metadata':str(args.saved.expanduser().resolve()),'map_prefix':saved['map_prefix'],'initial_pose':pose,'confirmed_same_pose':args.same_pose,'motion_enabled':False,'velocity_subscription':'/relocalization/cmd_vel_disabled','navigation_started':False,'new_mapping_started':False,'source_map_files':saved['files']}
    (folder/'session.json').write_text(json.dumps(metadata,indent=2)+'\n')
    # Keep mapping latest_session/latest_room_mapping untouched; localization is
    # a consumer of a particular saved map, not a replacement mapping result.
    (root/'latest_localization.txt').write_text(str(folder)+'\n')
    profile=Path(get_package_share_directory('rosdemo_navigation'))/'config/fastdds_udp.xml'
    os.environ.update(ROS_DOMAIN_ID='0',ROS_LOCALHOST_ONLY='0',RMW_IMPLEMENTATION='rmw_fastrtps_cpp',FASTRTPS_DEFAULT_PROFILES_FILE=str(profile),RMW_FASTRTPS_PUBLICATION_MODE='ASYNCHRONOUS',RMW_FASTRTPS_USE_QOS_FROM_XML='0',ROOM_SESSION_LOG=str(folder/'runtime.log'))
    os.environ.pop('FASTDDS_DEFAULT_PROFILES_FILE',None);os.set_inheritable(lock.fileno(),True)
    print('Localization only:',folder,'\nMap:',saved['map_prefix'],'\nInitial pose:',pose,'\nBase velocity input isolated; no Nav2 or exploration goals.',flush=True)
    cmd=['ros2','launch','rosdemo_auto_mapping','saved_localization.launch.py','session_directory:='+str(folder)]
    os.execvp('bash',['bash','-o','pipefail','-c','"$@" 2>&1 | tee -i -- "$ROOM_SESSION_LOG"','room-localization',*cmd])
