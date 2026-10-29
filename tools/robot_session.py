#!/usr/bin/python3
"""Manual robot session operations. Launches start paused; no boot service."""
import argparse,datetime,hashlib,json,math,os,subprocess,sys
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]
BASE=Path.home()/'rosdemo_checkpoints'

def stamp():return datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,value):p.write_text(json.dumps(value,indent=2)+'\n')
def checked_checkpoint(value):
 p=Path(value).expanduser() if value!='latest' else Path((BASE/'latest_robot_checkpoint.txt').read_text().strip())
 p=p.resolve();state=json.loads((p/'checkpoint.json').read_text());manifest=json.loads((p/'manifest.json').read_text())
 for row in manifest['critical_files']:
  f=Path(row['path'])
  if not f.is_file() or digest(f)!=row['sha256']:raise RuntimeError(f'Checkpoint file missing/changed: {f}')
 pose=state['last_map_pose_x_y_yaw'];assert len(pose)==3 and all(math.isfinite(x) for x in pose)
 return p,state

def observe(operation='status'):
 import rclpy
 from exploration_monitor import Monitor
 from tf2_ros import Buffer,TransformListener
 from rcl_interfaces.srv import GetParameters
 r=ROOT/'logs/sessions'/('ops_'+stamp());r.mkdir(parents=True)
 rclpy.init(args=[]);n=Monitor(r/'telemetry.jsonl');b=Buffer();listener=TransformListener(b,n)
 try:
  n.spin_for(3)
  if operation in ('start','pause'):
   if operation=='start' and n.state.get('external_navigation'):
    raise RuntimeError('Waypoint session: use its bounded client; direct start is disabled')
   n.set_enabled(operation=='start');n.spin_for(3)
   if bool(n.state.get('enabled'))!=(operation=='start'):raise RuntimeError('Supervisor did not confirm requested state')
  result=n.summary();result['pose_estimate']=None
  try:
   t=b.lookup_transform('map','base_footprint',rclpy.time.Time()).transform;q=t.rotation
   result['pose_estimate']=[t.translation.x,t.translation.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
  except Exception:pass
  result['last_joint_velocity']=n.rows['/joint_states'][-1]['velocity'] if n.rows['/joint_states'] else None
  c=n.create_client(GetParameters,'/slam_toolbox/get_parameters');result['slam_parameters']={}
  if c.wait_for_service(timeout_sec=2):
   names=['mode','map_file_name','occupancy_grid_snapshot','map_update_interval','occupancy_render_threads','publish_graph','do_loop_closing','runtime_timing'];f=c.call_async(GetParameters.Request(names=names));rclpy.spin_until_future_complete(n,f,timeout_sec=3)
   if f.done() and f.result():
    for key,v in zip(names,f.result().values):result['slam_parameters'][key]={1:v.bool_value,2:v.integer_value,3:v.double_value,4:v.string_value}.get(v.type)
  if operation=='pause' and (not result['last_joint_velocity'] or any(abs(v)>1e-6 for v in result['last_joint_velocity'])):
   raise RuntimeError('Paused request sent, but wheel stop is not confirmed; inspect robot')
  write(r/'status.json',result)
  print(json.dumps({'state':result['state'],'pose_estimate':result['pose_estimate'],'last_joint_velocity':result['last_joint_velocity'],'publishers':result['publishers'],'slam_parameters':result['slam_parameters'],'evidence':str(r)},indent=2))
  return result
 finally:n.file.close();n.destroy_node();rclpy.try_shutdown()

def running_parameters():
 matches=[]
 for p in Path('/proc').iterdir():
  if not p.name.isdigit():continue
  try:args=[x.decode() for x in (p/'cmdline').read_bytes().split(b'\0') if x]
  except (OSError,UnicodeDecodeError):continue
  for i in range(min(2,len(args))):
   if Path(args[i]).name=='ros2' and args[i+1:i+4]==['launch','rosdemo_exploration','bringup.launch.py']:
    matches.append(dict(x.split(':=',1) for x in args[i+4:] if ':=' in x));break
 if len(matches)!=1:raise RuntimeError('Expected one managed exploration/mapping launch for configuration capture')
 m=matches[0]
 return (Path(m.get('slam_params_file',ROOT/'src/rosdemo_exploration/config/mapper_exploration.yaml')),
         Path(m.get('nav_params_file',ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml')))

def freeze(saved,evidence,slam_file,nav_file):
 state=json.loads(saved.read_text());prefix=Path(state['prefix']);pose=state['pose']
 cp=BASE/('robot_'+stamp());cp.mkdir(parents=True)
 params=yaml.safe_load(slam_file.read_text());v=params['slam_toolbox']['ros__parameters'];v.update(use_sim_time=False,mode='mapping',map_file_name=str(prefix),map_start_pose=pose,map_start_at_dock=False,use_map_saver=True)
 (cp/'mapper_resume.yaml').write_text(yaml.safe_dump(params,sort_keys=False))
 v.update(mode='localization',minimum_travel_distance=0.,minimum_travel_heading=.1,use_map_saver=False)
 (cp/'localization.yaml').write_text(yaml.safe_dump(params,sort_keys=False))
 (cp/'nav2_snapshot.yaml').write_bytes(nav_file.read_bytes())
 meta={'map_prefix':str(prefix),'last_map_pose_x_y_yaw':pose,'estimated_pose_only':True,'moved_vehicle_requires_relocalization':True,'map_saved':True,'acceptance_is_separate_from_saving':True,'evidence':str(evidence),'runtime_slam_params_file':str(slam_file),'runtime_nav_params_file':str(nav_file),'supervisor_state':state['state']}
 write(cp/'checkpoint.json',meta)
 files=[Path(str(prefix)+s) for s in ['.yaml','.pgm','.posegraph','.data']]+list(cp.glob('*.yaml'))+[cp/'checkpoint.json']
 files += [ROOT/x for x in ['tools/robot.sh','tools/robot_session.py','tools/save_exploration_state.py','tools/bounded_waypoint_trial.py','src/rosdemo_exploration/launch/bringup.launch.py','src/rosdemo_exploration/scripts/exploration_session.py','src/rosdemo_exploration/config/mapper_exploration.yaml','src/rosdemo_exploration/config/central_6m_route.json','src/rosdemo_navigation/config/fastdds_udp.xml','src/rosdemo_exploration/config/nav2_exploration.yaml','src/rosdemo_localization/config/ekf_authoritative.yaml','src/slam_toolbox/include/slam_toolbox/occupancy_snapshot.hpp','src/slam_toolbox/src/slam_toolbox_common.cpp','src/slam_toolbox/rosdemo_runtime_patch.json','install/slam_toolbox/lib/libtoolbox_common.so','install/slam_toolbox/lib/libasync_slam_toolbox.so','install/slam_toolbox/lib/liblocalization_slam_toolbox.so','install/slam_toolbox/lib/slam_toolbox/async_slam_toolbox_node','install/slam_toolbox/lib/slam_toolbox/localization_slam_toolbox_node','install/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver']]
 files += list((ROOT/'src/rosdemo_description/urdf').rglob('*.xacro'))
 for package in ['rosdemo_base','rosdemo_description','rosdemo_lidar','rosdemo_localization']:
  files += list((ROOT/'src'/package/'config').rglob('*.yaml'))
 rows=[{'path':str(p),'bytes':p.stat().st_size,'sha256':digest(p)} for p in dict.fromkeys(files)]
 write(cp/'manifest.json',{'critical_files':rows})
 (cp/'README.md').write_text('Saved map and estimated stopped pose; no automatic launch or motion.\nCheck hashes first. If physically unmoved, localize --checkpoint latest --same-pose.\nIf moved, use an explicit initial pose and verify PC RViz before motion.\nMapping and localization acceptance are recorded separately from this save operation.\n')
 checked_checkpoint(str(cp));BASE.mkdir(exist_ok=True);temp=BASE/'latest_robot_checkpoint.tmp';temp.write_text(str(cp)+'\n');temp.replace(BASE/'latest_robot_checkpoint.txt');print('CHECKPOINT:',cp)
 return cp

def launch(args):
 cp=state=None
 if args.checkpoint:cp,state=checked_checkpoint(args.checkpoint)
 if cp and not args.same_pose and args.initial_pose is None:raise RuntimeError('Saved pose needs --same-pose or explicit --initial-pose; moved cars require relocalization')
 if args.mode=='localize' and cp is None:raise RuntimeError('localize requires --checkpoint')
 if args.mode=='localize' and args.real:raise RuntimeError('localize always isolates motion; --real is only for mapping')
 if args.mode=='localize' and args.route:raise RuntimeError('A waypoint route requires mapping mode')
 route=None
 if args.route:
  route=json.loads(args.route.expanduser().read_text());bounds=route['bounds']
  if route['frame']!='map' or len(bounds)!=4 or not all(math.isfinite(x) for x in bounds) or not(bounds[0]<bounds[1] and bounds[2]<bounds[3]):raise RuntimeError('Invalid map-frame route bounds')
  args.seconds=float(route['max_run_s'])
 if cp is None and args.initial_pose is not None:raise RuntimeError('Initial saved-map pose requires --checkpoint')
 if not 1<=args.seconds<=300:raise RuntimeError('This phase supports 1..300 seconds per run')
 r=ROOT/'logs/sessions'/('launch_'+stamp());r.mkdir(parents=True)
 pose=args.initial_pose if args.initial_pose is not None else state['last_map_pose_x_y_yaw'] if state else None
 if pose is not None and not all(math.isfinite(x) for x in pose):raise RuntimeError('Initial pose must be finite')
 if args.mode=='localize':
  cmd=['ros2','launch','rosdemo_mapping','relocalization_bringup.launch.py','map_file_name:='+state['map_prefix'],'params_file:='+str(cp/'localization.yaml'),*[f'{k}:={v}' for k,v in zip(['initial_x','initial_y','initial_yaw'],pose)]]
 else:
  p=cp/'mapper_resume.yaml' if cp else ROOT/'src/rosdemo_exploration/config/mapper_exploration.yaml';config=yaml.safe_load(p.read_text())
  if cp:config['slam_toolbox']['ros__parameters']['map_start_pose']=pose
  (r/'mapper.yaml').write_text(yaml.safe_dump(config,sort_keys=False));nav=cp/'nav2_snapshot.yaml' if cp else ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml'
  cmd=['ros2','launch','rosdemo_exploration','bringup.launch.py',f'enable_motion:={str(args.real).lower()}',f'max_run_s:={args.seconds}','slam_mode:=mapping','slam_params_file:='+str(r/'mapper.yaml'),'nav_params_file:='+str(nav)]
  if route:
   cmd += ['external_navigation:=true','patrol_bounds:='+json.dumps(route['bounds'])]
   write(r/'route.json',route)
 write(r/'command.json',{'pid':os.getpid(),'command':cmd,'mode':args.mode,'starts_paused':True,'initial_pose_is_estimate':True})
 print('Session:',r,'\nLaunch starts paused. Close keyboard control first.',flush=True)
 os.environ['ROSDEMO_SESSION_LOG']=str(r/'launch.log')
 os.execvp('bash',['bash','-o','pipefail','-c','"$@" 2>&1 | tee -- "$ROSDEMO_SESSION_LOG"','robot-launch',*cmd])

def main():
 p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='operation',required=True)
 for name in ['status','start','pause']:s.add_parser(name)
 c=s.add_parser('check');c.add_argument('checkpoint',nargs='?',default='latest')
 c=s.add_parser('launch');c.add_argument('mode',choices=['mapping','localize']);c.add_argument('--real',action='store_true');c.add_argument('--seconds',type=float,default=300.);c.add_argument('--checkpoint');c.add_argument('--same-pose',action='store_true');c.add_argument('--initial-pose',nargs=3,type=float);c.add_argument('--route',type=Path)
 c=s.add_parser('run-route');c.add_argument('route',type=Path);c.add_argument('--allow-motion',action='store_true')
 c=s.add_parser('save');c.add_argument('prefix')
 args=p.parse_args()
 if args.operation=='check':root,state=checked_checkpoint(args.checkpoint);print(json.dumps({'checkpoint':str(root),'state':state,'hashes':'all matched'},indent=2))
 elif args.operation=='launch':launch(args)
 elif args.operation=='run-route':
  if not args.allow_motion:raise RuntimeError('run-route requires explicit --allow-motion')
  route=args.route.expanduser().resolve();r=ROOT/'logs/sessions'/('waypoints_'+stamp());r.mkdir(parents=True)
  (r/'route.json').write_bytes(route.read_bytes());print('Waypoint evidence:',r,flush=True)
  os.execv(sys.executable,[sys.executable,str(ROOT/'tools/bounded_waypoint_trial.py'),str(r/'route.json'),str(r),'--allow-motion'])
 elif args.operation=='save':
  result=observe('pause')
  if result['slam_parameters'].get('mode')!='mapping':raise RuntimeError('Save new graphs in mapping mode; localization reuses its saved source graph')
  slam_file,nav_file=running_parameters();prefix=Path(args.prefix).expanduser();prefix=Path.home()/'rosdemo_maps'/prefix if len(prefix.parts)==1 else prefix.resolve();evidence=ROOT/'logs/sessions'/('save_'+stamp());evidence.mkdir(parents=True)
  if prefix.is_dir():raise RuntimeError('Map prefix must be a filename prefix, not a directory')
  subprocess.run([sys.executable,str(ROOT/'tools/save_exploration_state.py'),str(prefix),'--evidence',str(evidence)],check=True);freeze(evidence/'saved_state.json',evidence,slam_file,nav_file)
 else:observe(args.operation)
if __name__=='__main__':
 try:main()
 except (RuntimeError,AssertionError,FileNotFoundError) as e:print('ERROR:',e,file=sys.stderr);sys.exit(1)
