"""Pure UI status projection. Cached checks never grant motion permission."""
import re,time

def mapping_conflicts(names):
 names=set(names);issues=[]
 if names.intersection({'rosdemo_base_driver','slam_toolbox','controller_server','exploration_session'}):
  issues.append('旧底盘/定位/导航仍运行：先正常停止旧栈，再新建地图')
 if names.intersection({'rosdemo_object_detector','d455'}):
  issues.append('相机或识别仍在运行：请在原终端正常退出，再开始建图')
 return issues

def velocity_input_issue(task,cmd_publishers,disabled_publishers):
 """Graph snapshot only; discovery or node names do not provide exclusion."""
 if disabled_publishers:return '存在隔离定位速度输入或遥控，请先退出'
 if task=='map_room':
  if cmd_publishers:return '存在速度发布者或遥控，请先退出，再新建地图'
 elif task=='transition':
  if any(name!='scan_cmd_vel_guard' for name in cmd_publishers):return '存在其他速度输入或遥控，请先退出'
 elif sorted(cmd_publishers)!=['scan_cmd_vel_guard']:
  return '速度发布者不符合导航配置：请检查遥控、重复节点和雷达速度守卫'
 return None

def velocity_input_issue_with_discovery(task, read_graph, spin, *, timeout_s=.8, clock=time.monotonic):
 """Wait briefly for unnamed DDS endpoints; never waive an unknown source.

 ``read_graph`` returns endpoint-info sequences for /cmd_vel and the disabled
 input. A previously unnamed endpoint must resolve by its *same* GID and stay
 present; disappearance, missing identity, or timeout is not evidence of a
 safe publisher. The existing snapshot check remains authoritative.
 """
 unknown_names={'_NODE_NAME_UNKNOWN_','',None}
 unresolved_message='速度发布者节点名尚未解析或端点已消失，请稍后重新检查'
 deadline=clock()+timeout_s
 pending=set()
 while True:
  cmd,disabled=read_graph()
  names=[getattr(p,'node_name',None) for p in cmd]
  # Every isolated-topic publisher is a conflict, even before its name resolves.
  if disabled:return velocity_input_issue(task,names,disabled)
  unknown=[p for p in cmd if getattr(p,'node_name',None) in unknown_names]
  known=[getattr(p,'node_name',None) for p in cmd if getattr(p,'node_name',None) not in unknown_names]
  if task=='map_room' and cmd:return velocity_input_issue(task,names,disabled)
  if any(name!='scan_cmd_vel_guard' for name in known) or len(known)>1:
   return velocity_input_issue(task,names,disabled) or '速度发布者不符合导航配置'
  if not pending and not unknown:return velocity_input_issue(task,names,disabled)
  current={}
  for endpoint in cmd:
   try:gid=tuple(endpoint.endpoint_gid)
   except (AttributeError,TypeError):return unresolved_message
   if not gid or not any(gid) or gid in current:return unresolved_message
   current[gid]=getattr(endpoint,'node_name',None)
  for endpoint in unknown:
   pending.add(tuple(endpoint.endpoint_gid))
  # A disappearing endpoint cannot be silently treated as resolved.
  if any(gid not in current for gid in pending):return unresolved_message
  pending={gid for gid in pending if current[gid] in unknown_names}
  if not unknown and not pending:return velocity_input_issue(task,names,disabled)
  if clock()>=deadline:return unresolved_message
  spin(min(.05,max(0.0,deadline-clock())))

def search_startup_issue(runtime, task):
 if task not in ('find_bottle','find_object','resume_search') or not runtime.get('components'):
  return None
 if runtime.get('mode')!='search' or runtime.get('state')!='services_started' or runtime.get('error'):
  return '寻物模式尚未完成视觉启动后的导航复核，请先重新准备模式并检查日志'
 return None

def summarize(runtime,check,now=None):
 now=time.time() if now is None else now
 mode=runtime['mode'];parts=runtime.get('components',{})
 task={'mapping':'map_room','localization':'return_home','search':'find_bottle'}.get(mode)
 if runtime.get('external_processes'):return dict(state='external',message='存在其他终端的设备进程，请先正常退出',check_task=task)
 if runtime.get('state')=='degraded':return dict(state='failed',message='设备进程退出或启动异常，请查看日志',check_task=task)
 if runtime.get('state')=='starting':return dict(state='starting',message=runtime.get('note','正在等待设备就绪'),check_task=None)
 if mode=='standby':return dict(state='standby',message='待机，未准备任务设备',check_task=None)
 if mode=='maintenance':return dict(state='maintenance',message='维护模式：仅查看诊断与历史记录，不接受运动任务或自动标定',check_task=None)
 age=now-check.get('checked_unix_s',0)
 started=max((p.get('started_unix_s',0) for p in parts.values()),default=0)
 valid=0<=age<=10 and check.get('checked_unix_s',0)>=started and check.get('task')==task
 if valid:
  return dict(state='ready' if check.get('ready') else 'blocked',message='最近检查通过，发任务时仍重新检查' if check.get('ready') else '；'.join(check.get('issues',[])),check_task=task,check_age_s=round(age,1))
 if parts and now-started<45:return dict(state='starting',message='服务启动中，稍后点击检查当前模式就绪',check_task=task)
 return dict(state='unchecked',message='尚无近期就绪检查，请点击检查当前模式就绪',check_task=task)

def map_identity_issue(selected,loaded):
 # ``None`` means the legacy workflow did not select an environment; an
 # existing but malformed selection must never silently pass this check.
 if selected is None:return None
 if not isinstance(selected,dict) or not selected:return '所选地图身份无效，请重新选择地图'
 if not isinstance(loaded,dict) or not loaded:return '尚未确认实际加载地图，请等待定位启动后重新检查'
 selected_prefix=selected.get('map_prefix');loaded_prefix=loaded.get('prefix')
 selected_hash=selected.get('sha256');loaded_hash=loaded.get('sha256')
 def valid_hash(value):return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{64}',value) is not None
 if not isinstance(selected_prefix,str) or not selected_prefix.strip() or not valid_hash(selected_hash):
  return '所选地图身份不完整，请重新选择地图'
 if not isinstance(loaded_prefix,str) or not loaded_prefix.strip() or not valid_hash(loaded_hash):
  return '尚未确认实际加载地图，请等待定位启动后重新检查'
 if loaded.get('mode')!='localization':return 'SLAM 当前不是定位模式，请先准备定位导航'
 if selected_prefix!=loaded_prefix or selected_hash!=loaded_hash:
  return '实际加载地图与所选地图不一致，请停止旧定位并准备所选地图；不会提交运动任务'
 if 'files' in selected:
  from framework.map_bundle import digest_from_files,MapBundleError
  try:
   expected=digest_from_files(selected['files'])
   bundle=loaded.get('disk_bundle')
   if not isinstance(bundle,dict) or bundle.get('source')!='disk_artifact_snapshot':raise MapBundleError('missing bundle')
   observed=digest_from_files(bundle.get('files'))
   if expected!=observed or observed!=bundle.get('digest'):raise MapBundleError('bundle changed')
  except MapBundleError:
   return '所选地图完整文件版本未确认或已变化，请重新准备地图；不会提交运动任务'
 return None
