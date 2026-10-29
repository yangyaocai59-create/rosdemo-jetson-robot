#!/usr/bin/env python3
"""Explicit map-to-search handoff. Writes configuration only, never starts ROS."""
import argparse,hashlib,json,math,sys,time
from pathlib import Path
import yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'camera'))
from preview_object_mission import load_grid
from prepare_object_search import environment_only

def verify(saved):
 prefix=Path(saved['map_prefix'])
 if not prefix.is_absolute():raise ValueError('地图路径须为绝对路径')
 for ext in ('.yaml','.pgm','.posegraph','.data'):
  path=Path(str(prefix)+ext)
  if not path.is_file() or not path.stat().st_size or hashlib.sha256(path.read_bytes()).hexdigest()!=saved['files'][ext]['sha256']:raise ValueError('地图文件缺失或已变化：'+str(path))
 metadata=yaml.safe_load(Path(str(prefix)+'.yaml').read_text())
 if (prefix.parent/metadata['image']).resolve()!=Path(str(prefix)+'.pgm').resolve():raise ValueError('地图图片引用与校验文件不一致')

def prepare(saved,pose):
 verify(saved)
 anchor=saved['start_pose']
 for value in (anchor,pose):
  if not isinstance(value,list) or len(value)!=3 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in value):raise ValueError('起点或定位初值无效')
 if math.hypot(*anchor[:2])>=1e-4 or abs(anchor[2])>=1e-4:raise ValueError('当前监督器要求地图与建图起点轴对齐；未转换或覆盖实际位置')
 if saved['mode']=='rectangle':bounds=saved['rectangle']
 elif saved['mode']=='room':
  free,res,origin=load_grid(saved['map_prefix']+'.yaml');rows,cols=free.nonzero()
  if not len(rows):raise ValueError('地图没有已知自由空间')
  bounds=[origin[0]+int(cols.min())*res,origin[0]+(int(cols.max())+1)*res,origin[1]+int(rows.min())*res,origin[1]+(int(rows.max())+1)*res]
 else:raise ValueError('未知建图模式')
 env=environment_only(dict(mode='rectangle',map_prefix=saved['map_prefix'],rectangle=bounds,start_pose=anchor))
 config=yaml.safe_load((Path(saved['session_directory'])/'mapper.yaml').read_text());params=config['slam_toolbox']['ros__parameters']
 if any(params.get(k)!=v for k,v in {'map_frame':'map','odom_frame':'odom','base_frame':'base_footprint','scan_topic':'/scan','use_sim_time':False}.items()):raise ValueError('地图坐标系或时钟不匹配')
 params.update(mode='localization',map_file_name=saved['map_prefix'],map_start_pose=pose,map_start_at_dock=False,minimum_travel_distance=0.,minimum_time_interval=.5)
 home=dict(frame_id='map',name='mapping_start_region',map_prefix=saved['map_prefix'],map_sha256=saved['files']['.pgm']['sha256'],pose=anchor,departure_radius_m=.6,return_policy='current_task_departure_within_doorway')
 return env,config,home

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--saved',type=Path,required=True)
 g=p.add_mutually_exclusive_group(required=True);g.add_argument('--same-pose',action='store_true');g.add_argument('--initial-pose',type=float,nargs=3)
 p.add_argument('--root',type=Path,default=Path.home()/'rosdemo_tasks/search_environments');a=p.parse_args()
 saved=json.loads(a.saved.expanduser().read_text())
 if a.same_pose and not saved.get('pose_fresh_at_save'):raise ValueError('保存位置不新鲜，请提供定位初值')
 pose=saved.get('last_pose') if a.same_pose else a.initial_pose
 env,config,home=prepare(saved,pose)
 root=a.root.expanduser();root.mkdir(parents=True,exist_ok=True)
 folder=root/str(time.time_ns());folder.mkdir()
 (folder/'environment.json').write_text(json.dumps(env,indent=2))
 (folder/'home.json').write_text(json.dumps(home,indent=2))
 (folder/'localization.yaml').write_text(yaml.safe_dump(config,sort_keys=False))
 (folder/'manifest.json').write_text(json.dumps({'saved_metadata':str(a.saved.resolve()),'map_prefix':saved['map_prefix'],'files':saved['files'],'initial_pose':pose,'same_pose_confirmed':a.same_pose,'source_mode':saved['mode'],'motion_started':False},indent=2))
 temp=root/'active.tmp';temp.write_text(str(folder)+'\n');temp.replace(root/'active.txt')
 print('新地图搜索配置已准备：',folder,'\n未启动节点或行驶。关闭旧定位栈后启动 object_search.sh stack；须在PC RViz核对定位，再发起搜索。')
if __name__=='__main__':main()
