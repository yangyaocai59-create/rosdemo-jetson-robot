"""Room CLI: run explores, launch pauses for inspection, localize loads a saved map."""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,os,subprocess,time
import yaml
from ament_index_python.packages import get_package_share_directory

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
    from .session_plan import SessionOptions, session_directory, build_session_plan, publish_session_plan
    name=a.name or datetime.datetime.now().strftime('room_%Y%m%d_%H%M%S')
    folder=session_directory(BASE,name)
    versions=subprocess.run(['dpkg-query','-W','-f=${Package} ${Version}\n','ros-humble-nav2-bringup','ros-humble-robot-localization','ros-humble-slam-toolbox'],capture_output=True,text=True).stdout
    options=SessionOptions(**{key:getattr(a,key) for key in SessionOptions.__dataclass_fields__})
    files=build_session_plan(options,folder=folder,
        room_config=yaml.safe_load((a.config or share/'config/room.yaml').read_text()),
        mapper_config=yaml.safe_load((old/'config/mapper_exploration.yaml').read_text()),
        nav_config=yaml.safe_load((old/'config/nav2_exploration.yaml').read_text()),
        software_versions=versions,
        software_manifest={str(q):hashlib.sha256(q.read_bytes()).hexdigest() for q in Path(__file__).parent.glob('*.py')})
    metadata=publish_session_plan(folder,files)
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
