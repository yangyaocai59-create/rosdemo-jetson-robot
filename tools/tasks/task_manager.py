"""Single-task orchestration. No ROS velocity publisher, queue, or automatic retry."""
import json,os,signal,subprocess,threading,time,uuid,fcntl,copy,math
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'camera'))
from search_result import describe
from mapping_adapter import outcome as mapping_outcome

class Conflict(Exception):pass

class Manager:
 def __init__(self,root,photos,launcher,spawn=subprocess.Popen,preflight=None):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
  self.photos=Path(photos).resolve();self.photos.mkdir(parents=True,exist_ok=True)
  self.preflight=preflight;self.launcher=Path(launcher);self.spawn=spawn;self.lock=threading.RLock();self.process=None;self.log=None
  self.current=None;self.requests={};self.events=[];self.sequence=0
  try:
   saved=json.loads((self.root/'manager.json').read_text())
   self.current=saved['current'];self.requests=saved.get('requests',{})
   self.sequence=saved.get('sequence',0)
  except FileNotFoundError:pass
  try:
   self.events=[json.loads(line) for line in (self.root/'events.jsonl').read_text().splitlines()[-200:]]
  except (FileNotFoundError,ValueError):pass
  if self.current and self.current['state'] not in ('finished','interrupted'):
   self.current.update(state='interrupted',message='调度服务重启；任务未自动恢复，停车状态待核对')
   self._event('service_interrupted',self.current['message'])
 def _save(self):
  p=self.root/'manager.tmp';p.write_text(json.dumps({'current':self.current,'requests':self.requests,'sequence':self.sequence},ensure_ascii=False));p.replace(self.root/'manager.json')
 def _event(self,code,message):
  self.sequence+=1
  row={'schema_version':1,'sequence':self.sequence,'task_id':(self.current or {}).get('id'),'code':code,'text':message,'unix_s':time.time()}
  self.events.append(row);self.events=self.events[-200:]
  with (self.root/'events.jsonl').open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
  self._save()
 def start(self,payload):
  with self.lock:
   if payload.get('task') not in ('find_bottle','map_room','resume_search','return_home') or payload.get('allow_motion') is not True:raise ValueError('仅支持find_bottle/map_room，需明确allow_motion=true')
   task=payload['task'];options=payload.get('mapping',{})
   if not isinstance(options,dict):raise ValueError('mapping须为对象')
   mode=options.get('mode','room')
   if mode not in ('room','rectangle'):raise ValueError('建图模式无效')
   if task=='map_room' and payload.get('new_map_confirmed') is not True:raise ValueError('新建地图须明确确认，不会删除历史地图')
   sizes=[options.get('forward',6),options.get('left',1),options.get('right',9)]
   if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not 0<=x<=20 for x in sizes) or sizes[0]<=0 or sizes[2]<=0:raise ValueError('范围参数无效')
   key=payload.get('request_id')
   if not isinstance(key,str) or not 8<=len(key)<=100:raise ValueError('request_id长度须为8至100')
   if key in self.requests:return {'id':self.requests[key],'duplicate':True}
   self.poll()
   if self.process is not None or (self.current and (self.current['state']=='interrupted' or (self.current.get('result',{}).get('stopped_verified') is False and not self.current.get('operator_stop_ack')))):raise Conflict('仍有任务或上次任务未核对；不能重复启动')
   recovery=None
   if task in ('resume_search','return_home'):
    if not self.current or payload.get('parent_task_id')!=self.current['id'] or payload.get('recovery_confirmed') is not True:raise ValueError('恢复需匹配上次任务并确认当前定位与现场条件')
    result=dict(self.current.get('result') or {})
    if not result.get('map_sha256'):
     try:
      plan=json.loads((Path(self.current['directory'])/'fresh_plan.json').read_text())
      result.update(map_prefix=plan['map_prefix'],map_sha256=plan['map_sha256'])
     except (OSError,ValueError,KeyError):pass
    if self.current['task']=='map_room' or result.get('stopped_verified') is not True or result.get('returned') or not result.get('map_sha256') or not result.get('home'):raise Conflict('上次结果没有可用恢复记录，请从门口发起新任务')
    recovery_dir=self.root/'recovery';recovery_dir.mkdir(exist_ok=True)
    recovery=str(recovery_dir/(self.current['id']+'.json'))
    Path(recovery).write_text(json.dumps(result,ensure_ascii=False,indent=2))
   if self.preflight:
    check=self.preflight(task)
    if not check.get('ready'):raise Conflict('；'.join(check.get('issues') or ['就绪检查未通过']))
   if self.current:
    archive=self.root/'history';archive.mkdir(exist_ok=True)
    (archive/(self.current['id']+'.json')).write_text(json.dumps(self.current,ensure_ascii=False,indent=2))
   task_id=uuid.uuid4().hex;directory=self.photos/f'{task}_{time.strftime("%Y%m%d_%H%M%S")}_{task_id[:8]}'
   env=dict(os.environ,ROSDEMO_SEARCH_OUTPUT=str(directory))
   if recovery:env.update(ROSDEMO_RECOVERY_RESULT=recovery,ROSDEMO_SEARCH_OPERATION=task)
   command=['bash',str(self.launcher),'search']
   if task=='map_room':
    adapter=Path(__file__).with_name('mapping_adapter.py')
    command=['bash',str(self.launcher),'mapping-adapter','--output',str(directory),'--mode',mode]
    if mode=='rectangle':
     for flag,value in zip(('--forward','--left','--right'),sizes):command.extend([flag,str(value)])
   self.log=(self.root/f'{task_id}.log').open('wb')
   try:self.process=self.spawn(command,env=env,stdin=subprocess.DEVNULL,stdout=self.log,stderr=subprocess.STDOUT,start_new_session=True)
   except Exception:
    self.log.close();self.log=None;raise
   task_message='建图任务已提交，正在检查就绪条件' if task=='map_room' else '找瓶子任务已提交，正在检查就绪条件'
   if recovery:task_message='恢复任务已提交，重新核对定位和安全门控'
   self.current={'parent_task_id':payload.get('parent_task_id') if recovery else None,'id':task_id,'task':task,'state':'preparing','message':task_message,'directory':str(directory),'started_unix_s':time.time(),'cancel_requested':False}
   self.stale_status=False;self.last_progress=time.monotonic();self.requests[key]=task_id
   self._event('task_started',self.current['message']);return {'id':task_id,'duplicate':False}
 def cancel(self,task_id):
  with self.lock:
   self.poll()
   if not self.current or self.current['id']!=task_id:raise Conflict('任务ID不匹配，未取消其他任务')
   if self.process is not None and not self.current['cancel_requested']:
    self.current['cancel_requested']=True;self.current.update(state='cancelling',message='已请求取消，等待安全停车确认')
    try:self.process.send_signal(signal.SIGINT)
    except ProcessLookupError:pass
    self._event('cancel_requested',self.current['message'])
   return self.current.copy()
 def acknowledge_stop(self,task_id,confirmed):
  with self.lock:
   if confirmed is not True or not self.current or self.current['id']!=task_id:raise ValueError('需匹配任务ID并明确现场停车确认')
   self.poll()
   if self.process is not None:raise Conflict('进程仍在运行，先取消任务')
   lockpath=Path('/tmp')/f'rosdemo-object-search-{os.getuid()}.lock'
   if self.current.get('task')=='map_room':lockpath=Path.home()/'rosdemo_room_sessions/launch.lock'
   lockpath.parent.mkdir(parents=True,exist_ok=True)
   with lockpath.open('a') as f:
    try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise Conflict('仍有搜索进程持有锁，请先停止它')
    self.current.update(state='finished',operator_stop_ack=True,message='现场已确认停车；未将上轮任务改记为成功')
    self._event('operator_stop_ack',self.current['message'])
   return self.current.copy()
 def poll(self):
  with self.lock:
   if self.process is None:return
   directory=Path(self.current['directory']);code=self.process.poll()
   if code is None:
    try:status=json.loads((directory/'status.json').read_text())
    except (FileNotFoundError,json.JSONDecodeError):status=None
    stamp=status.get('updated_unix_s') if isinstance(status,dict) else None
    fresh=isinstance(stamp,(int,float)) and not isinstance(stamp,bool) and math.isfinite(stamp) and -2<=time.time()-stamp<=15
    valid=fresh and isinstance(status.get('state'),str) and isinstance(status.get('message'),str)
    stale=not valid and time.time()-self.current['started_unix_s']>15
    if stale and not getattr(self,'stale_status',False):
     self.stale_status=True
     self._event('status_stale','任务状态暂未更新，不能确认当前进度或停车；请查看现场与日志')
    if valid:
     if getattr(self,'stale_status',False):
      self.stale_status=False;self._event('status_recovered','任务状态更新已恢复')
     if not self.current['cancel_requested'] and status['state']!='finished' and (status['state'],status['message'])!=(self.current['state'],self.current['message']):
      self.current.update(state=status['state'],message=status['message']);self._event(status['state'],status['message'])
    if time.monotonic()-getattr(self,'last_progress',time.monotonic())>=60:
     self.last_progress=time.monotonic()
     text=self.current['message'] if valid else '任务状态暂未更新，请查看页面；不代表任务已完成'
     self._event('progress',text)
    return
   try:result=json.loads((directory/'result.json').read_text())
   except (FileNotFoundError,json.JSONDecodeError):result={'error':f'进程退出码{code}，没有最终结果。查看任务日志；不能推定已停车。','stopped_verified':False,'returned':False,'photo':None}
   if code!=0 and not result.get('error'):result=dict(result,error=f'任务进程异常退出：{code}，不能判为成功')
   self.stale_status=False
   outcome=mapping_outcome(result) if self.current['task']=='map_room' else describe(result)
   self.current.update(state='finished',message=outcome['message'],outcome=outcome,result=result,exit_code=code)
   self.process=None
   if self.log:self.log.close();self.log=None
   self._event(outcome['code'],outcome['message'])
 def status(self):
  with self.lock:
   self.poll()
   recoverable=False
   if self.current and self.current.get('result',{}).get('stopped_verified') and not self.current.get('result',{}).get('returned') and self.current['task']!='map_room':
    recoverable=bool(self.current['result'].get('home') and (self.current['result'].get('map_sha256') or (Path(self.current['directory'])/'fresh_plan.json').is_file()))
   return {'recoverable':recoverable,'schema_version':1,'current':copy.deepcopy(self.current),'last_sequence':self.sequence,'capabilities':['find_bottle','map_room','cancel','resume_search','return_home'],'auto_resume':False,'status_stale':getattr(self,'stale_status',False)}
 def history(self):
  with self.lock:
   rows=[]
   for p in sorted((self.root/'history').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:20]:
    try:rows.append(json.loads(p.read_text()))
    except (ValueError,OSError):continue
   return rows
 def event_list(self,after):
  with self.lock:return [dict(e) for e in self.events if e['sequence']>after]
 def photo(self):
  with self.lock:
   result=(self.current or {}).get('result') or {};saved=(result.get('photo') or {}).get('saved')
   if not saved:raise FileNotFoundError('本轮尚无照片')
   p=(Path(saved)/'detected.png').resolve()
   if not p.is_relative_to(self.photos):raise ValueError('照片路径不在结果目录内')
   return p
 def shutdown(self):
  with self.lock:
   if self.process:self.cancel(self.current['id'])
  end=time.monotonic()+8
  while self.process and time.monotonic()<end:self.poll();time.sleep(.1)
  if self.process:
   with self.lock:
    self.current.update(state='interrupted',message='服务退出时尚未确认任务结束，请现场核对停车')
    self._event('stop_unverified',self.current['message'])
