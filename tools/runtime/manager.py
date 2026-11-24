"""Own only service processes launched here. Mode changes never submit motion goals."""
import copy,json,os,re,signal,subprocess,threading,time
from pathlib import Path
from framework.evidence import environment_fingerprint,file_records
from framework.persistence import write_json
from framework.policy import ROOT
from framework.authority_protocol import AuthorityError,digest
from framework.mapping_bootstrap import cleanup_receipt

MODES={'standby':(), 'maintenance':(), 'mapping':(), 'localization':('stack',), 'search':('stack','vision')}
WATCH={'rosdemo_base_driver','c1_supervisor','exploration_session','async_slam_toolbox_node','localization_slam_toolbox_node','controller_server','nav2_managed_container','scan_cmd_vel_guard.py','nav2_startup_guard.py','realsense2_camera_node','rosdemo_safe_keyboard_teleop','pc_keyboard_teleop.py','run_object_search.py','room_mapping','detect_objects.py','detect.py'}
STARTUP_SCRIPTS={'object_search.sh','start_object_vision.sh','start_d455_preview.sh','start_detection.sh'}

def watched_name(args):
 """Identify owned-capability processes, including shells before ROS nodes exist.

 Only exact argv elements are considered; arbitrary shell text is not proof that
 a launch is running. The ROS launch wrapper may have a Python interpreter in
 argv[0], so its package and launch file cannot be confined to the first three
 arguments. This is a conservative process-discovery hint, not ownership proof.
 """
 names=[Path(arg).name for arg in args]
 if not names:return None
 # Treat only an executable or the script argument of a known interpreter as
 # the process name, not an arbitrary argument of an unrelated command.
 interpreters={'bash','sh','dash'}
 def interpreter(name):return name in interpreters or re.fullmatch(r'python(?:\d+(?:\.\d+)?)?',name) is not None
 index=0
 if names[0]=='env' and len(names)>2 and interpreter(names[1]):index=2
 elif interpreter(names[0]) and len(names)>1:index=1
 # Only these non-executing Python flags may precede a script. Never treat
 # python -c/-m or shell command text as an owned launcher.
 if (names[0].startswith('python') or names[0]=='env' and len(names)>1 and names[1].startswith('python')):
  while index<len(names) and names[index] in ('-s','-B','-E','-I','-u'):index+=1
  if index>=len(names):return None
 name=names[index]
 if name in WATCH or name in STARTUP_SCRIPTS:return name
 if name=='ros2' and names[index+1:index+4]==['launch','rosdemo_exploration','bringup.launch.py']:
  return 'rosdemo_exploration/bringup.launch.py'
 if name=='ros2' and names[index+1:index+3]==['launch','navigation.launch.py']:
  return 'rosdemo_navigation/navigation.launch.py'
 if name=='ros2' and names[index+1:index+4]==['launch','rosdemo_navigation','navigation.launch.py']:
  return 'rosdemo_navigation/navigation.launch.py'
 return None

def processes():
 rows=[]
 for p in Path('/proc').iterdir():
  if not p.name.isdigit():continue
  try:
   args=[x.decode() for x in (p/'cmdline').read_bytes().split(b'\0') if x]
   name=watched_name(args)
   if name is None:continue
   rows.append({'pid':int(p.name),'group':os.getpgid(int(p.name)),'name':name})
  except (OSError,UnicodeError,StopIteration):continue
 return rows

def group_alive(group):
 try:os.killpg(group,0);return True
 except ProcessLookupError:return False

class Runtime:
 def __init__(self,root,launcher,probe,spawn=subprocess.Popen,scan=processes,signal_group=os.killpg,alive=group_alive,clock=time.monotonic,sleep=time.sleep,startup_limits=None):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
  self.launcher=Path(launcher);self.probe=probe;self.spawn=spawn;self.scan=scan;self.signal_group=signal_group;self.alive=alive
  self.lock=threading.RLock();self.children={};self.mode='standby';self.error=None
  self.clock=clock;self.sleep=sleep;self.startup_limits=startup_limits or {'stack':45.0,'vision':20.0};self.startup=None
  self.startup_guard=threading.Lock();self.startup_cancel=threading.Event();self.switch_active=False;self.parent_cancel=None
  self.mapping_preparation=None
  self.mapping_component=None
  self.mapping_active=False
  self.mapping_retirement=None
  self.navigation_session=None;self.navigation_active=False;self.navigation_retirement=None
 def _navigation_pending(self):
  owner=self.navigation_session
  if owner is None:return False
  state=owner.snapshot()
  return (state['unresolved'] or self.navigation_retirement is None
          or self.navigation_retirement['navigation_session_id']!=state['navigation_session_id'])
 def attach_installed_mapping(self,manifest,*,environment,log_path,boot_id,ready_probe,
                              zero_supplier,invalidate_context,timeout_s=25.):
  """Explicit trusted assembly: verify a fixed SLAM component, do not start it.

  Actual producer/wheel/output and graph probes must come from this runtime.
  Existing full-stack exclusion still applies at prepare_mapping; this does
  not permit a second mapper or admit a map_room motion task.
  """
  from runtime.mapping_component import InstalledMappingComponent
  component=InstalledMappingComponent(manifest,environment=environment,log_path=log_path,spawn=self.spawn)
  owner=component.preparation_owner(boot_id=boot_id,ready_probe=ready_probe,zero_supplier=zero_supplier,
      invalidate_context=invalidate_context,clock=self.clock,timeout_s=timeout_s)
  self.attach_mapping_preparation(owner,component=component)
  return component
 @staticmethod
 def _mapping_component_owner(owner,component):
  if component is None:return
  from runtime.mapping_component import InstalledMappingComponent
  if (not isinstance(component,InstalledMappingComponent)
      or owner.spawn!=component.spawn_paused or owner.finish!=component.finish_owned):
   raise ValueError('original installed mapping component owner required')
 def attach_mapping_preparation(self,owner,*,component=None):
  """Trusted runtime wiring only; no HTTP construction or automatic launch."""
  from runtime.mapping_preparation import MappingPreparationOwner
  if not isinstance(owner,MappingPreparationOwner):raise ValueError('owned mapping preparation required')
  self._mapping_component_owner(owner,component)
  with self.lock,self.startup_guard:
   if self.switch_active or self.mapping_preparation is not None:raise RuntimeError('mapping preparation already attached or mode changing')
   self.mapping_preparation=owner;self.mapping_component=component
 def prepare_mapping(self,ticket):
  with self.startup_guard:
   if self.switch_active:raise RuntimeError('mode transition already active')
   owner=self.mapping_preparation
   if owner is None:raise RuntimeError('zero-only mapping preparation owner not attached')
   # A full legacy stack contains its own SLAM; never add a second mapper.
   if 'stack' in self.children or self.external():raise RuntimeError('existing robot stack prevents separate mapping preparation')
   self.switch_active=True;self.mapping_active=True
  try:return owner.prepare(ticket)
  finally:
   with self.startup_guard:self.switch_active=False;self.mapping_active=False
 def mapping_admission(self):
  """Short precheck before creating a new localization epoch; no launch."""
  with self.startup_guard:
   if self.switch_active or self.mapping_preparation is None:return False
   value=self.mapping_preparation.snapshot()
   return value['state']=='EMPTY' and value['ticket'] is None and not value['cancellation_requested']
 def reserve_mapping(self,ticket):
  """Own the pre-spawn attempt before the coordinator waits for input facts."""
  with self.startup_guard:
   if self.switch_active or self.mapping_preparation is None:
    raise AuthorityError('MAPPING_RESERVATION_UNAVAILABLE')
   return self.mapping_preparation.reserve(ticket)
 def finish_mapping(self,ticket,commit):
  """Clean original child, persist evidence, retire context, persist handoff.

  commit is the coordinator's short idempotent context retirement, never a
  task or process launch. A failed write/commit retains the original owner.
  """
  if not callable(commit):raise ValueError('trusted context retirement callback required')
  with self.startup_guard:
   if self.switch_active:raise AuthorityError('MAPPING_RETIREMENT_BUSY')
   owner=self.mapping_preparation
   if owner is None or owner.snapshot()['ticket']!=ticket:
    raise AuthorityError('MAPPING_RETIREMENT_IDENTITY_MISMATCH')
   if self._navigation_pending():
    raise AuthorityError('NAVIGATION_HANDOFF_REQUIRED_BEFORE_MAPPING_RETIREMENT')
   self.mapping_retirement=None
   self.switch_active=True;self.mapping_active=True
  try:
   cleanup=owner.close();snapshot=owner.snapshot()
   receipt=cleanup_receipt(dict(schema_version=1,boot_id=owner.boot_id,ticket=copy.deepcopy(ticket),
       session_id=snapshot['session_id'],state=snapshot['state'],cleanup=cleanup),ticket,owner.boot_id)
   # Same deterministic evidence path on retry; separate sessions never erase
   # one another. Failed fsync must not release ownership in memory.
   path=self.root/('mapping_retirement_'+digest(dict(boot_id=owner.boot_id,ticket=ticket))+'.json')
   write_json(path,dict(state='CLEANED',receipt=receipt))
   result=commit(copy.deepcopy(receipt))
   if not isinstance(result,dict) or result.get('state')!='INVALID' or result.get('reason_code')!='MAPPING_SESSION_RETIRED':
    raise AuthorityError('MAPPING_CONTEXT_RETIREMENT_UNCONFIRMED')
   write_json(path,dict(state='RETIRED',receipt=receipt,context=result))
   with self.startup_guard:self.mapping_retirement=copy.deepcopy(receipt)
   return copy.deepcopy(receipt)
  finally:
   with self.startup_guard:self.switch_active=False;self.mapping_active=False
 def replace_mapping_preparation(self,owner,*,previous_ticket,component=None):
  """Explicit trusted replacement after cleanup AND context retirement."""
  from runtime.mapping_preparation import MappingPreparationOwner
  if not isinstance(owner,MappingPreparationOwner):raise ValueError('owned mapping preparation required')
  self._mapping_component_owner(owner,component)
  with self.lock,self.startup_guard:
   old=self.mapping_preparation
   if self.switch_active:raise AuthorityError('MAPPING_RETIREMENT_BUSY')
   if self._navigation_pending():
    raise AuthorityError('NAVIGATION_HANDOFF_REQUIRED_BEFORE_MAPPING_RETIREMENT')
   if (old is None or self.mapping_retirement is None
       or self.mapping_retirement['ticket']!=previous_ticket or old.snapshot()['ticket']!=previous_ticket
       or old.snapshot()['state']!='CLOSED'):
    raise AuthorityError('MAPPING_PREVIOUS_SESSION_NOT_RETIRED')
   fresh=owner.snapshot()
   if (owner is old or fresh['state']!='EMPTY' or fresh['cancellation_requested']
       or fresh['ticket'] is not None or fresh['boot_id']!=old.boot_id):
    raise AuthorityError('MAPPING_REPLACEMENT_NOT_FRESH')
   self.mapping_preparation=owner;self.mapping_component=component;self.mapping_retirement=None
 def mapping_task_evidence(self,directory,*,localization,context_id):
  """Bind task files to the ORIGINAL prepared SLAM owner and READY context.

  Trusted assembly only. This verifies neither Nav2's loaded configuration nor
  final-output ownership, and cannot open ManagedControl's map_room admission.
  Disk inventory runs outside lifecycle locks so cancel/retirement can proceed.
  The final short checks follow Runtime -> owner -> context lock ordering, as
  the existing confirmation/retirement paths do; no external callback inside.
  """
  from framework.localization_epoch import LocalizationContextAuthority
  if not isinstance(localization,LocalizationContextAuthority):
   raise ValueError('original localization context authority required')
  with self.startup_guard:
   owner,component=self.mapping_preparation,self.mapping_component
   if self.switch_active or owner is None or component is None:
    raise AuthorityError('MAPPING_TASK_COMPONENT_UNAVAILABLE')
   self._mapping_component_owner(owner,component)
   startup=copy.deepcopy(owner.receipt)
   with owner.confirmation(startup):
    expected=localization.require(context_id)
    if (expected.get('schema_version')!=2 or expected.get('mode')!='mapping'
        or expected.get('map_identity_kind')!='live_mapping_session'
        or expected.get('mapping_session_id')!=owner.session
        or expected.get('boot_id')!=owner.boot_id
        or expected.get('epoch_seq')!=owner.ticket['epoch_seq']
        or expected.get('map_bundle_digest') is not None
        or component.process is not owner.process or component.session!=owner.session):
     raise AuthorityError('MAPPING_TASK_CONTEXT_MISMATCH')
    session_id=owner.session
  evidence=component.task_session_evidence(directory,session_id)
  with self.startup_guard:
   if (self.switch_active or self.mapping_preparation is not owner
       or self.mapping_component is not component):
    raise AuthorityError('MAPPING_TASK_OWNER_CHANGED')
   self._mapping_component_owner(owner,component)
   with owner.confirmation(startup):
    current=localization.require(context_id)
    # New live map revisions are normal, but a changed publisher/departure or
    # epoch is not. Never compare only the display's cached READY flag.
    stable=lambda value:{k:v for k,v in value.items() if k!='map_revision'}
    if (stable(current)!=stable(expected) or component.process is not owner.process
        or component.session!=session_id):
     raise AuthorityError('MAPPING_TASK_CONTEXT_MISMATCH')
    return dict(evidence,localization_context=current,
        registered_process_id=owner.process.pid,
        scope='original_mapping_owner_and_session_files_only')
 def cancel_mapping_preparation(self):
  owner=self.mapping_preparation
  return owner.cancel() if owner is not None else None
 def attach_mapping_navigation(self,*,directory,localization,context_id,environment,log_path,
                               zero_check,ready_probe,timeout_s=45.):
  """Register one source-only Nav2 owner against the original READY mapper.

  No spawn here. The returned configuration/graph evidence is not sufficient
  to enable task admission or assert running parameter/loaded-code identity.
  """
  from runtime.navigation_session import OwnedNavigationSession
  with self.startup_guard:
   if self.switch_active:raise AuthorityError('NAVIGATION_PREPARATION_BUSY')
   previous=self.navigation_session
   if self._navigation_pending():
    raise AuthorityError('NAVIGATION_PREVIOUS_SESSION_UNRESOLVED')
   owner,component=self.mapping_preparation,self.mapping_component
   if owner is None or component is None:raise AuthorityError('MAPPING_TASK_COMPONENT_UNAVAILABLE')
  evidence=self.mapping_task_evidence(directory,localization=localization,context_id=context_id)
  startup=copy.deepcopy(owner.receipt)
  def context_check():
   with self.startup_guard:
    if self.mapping_preparation is not owner or self.mapping_component is not component:
     raise AuthorityError('NAVIGATION_MAPPING_OWNER_CHANGED')
    with owner.confirmation(startup):
     if component.process is not owner.process or component.session!=owner.session:
      raise AuthorityError('NAVIGATION_MAPPING_OWNER_CHANGED')
     return localization.require(context_id)
  candidate=OwnedNavigationSession(component.manifest,evidence,environment=environment,log_path=log_path,
      context_check=context_check,zero_check=zero_check,ready_probe=ready_probe,spawn=self.spawn,
      clock=self.clock,timeout_s=timeout_s)
  context_check()
  with self.startup_guard:
   if (self.switch_active or self.navigation_session is not previous
       or self.mapping_preparation is not owner or self.mapping_component is not component):
    raise AuthorityError('NAVIGATION_PREPARATION_SUPERSEDED')
   with owner.confirmation(startup):
    current=localization.require(context_id)
    stable=lambda v:{k:x for k,x in v.items() if k!='map_revision'}
    if stable(current)!=stable(evidence['localization_context']):
     raise AuthorityError('NAVIGATION_MAPPING_CONTEXT_CHANGED')
    self.navigation_session=candidate;self.navigation_retirement=None
  return candidate
 def prepare_navigation(self):
  with self.startup_guard:
   if self.switch_active or self.navigation_session is None:
    raise AuthorityError('NAVIGATION_PREPARATION_UNAVAILABLE')
   if 'stack' in self.children or self.external():
    raise AuthorityError('NAVIGATION_EXTERNAL_STACK_PRESENT')
   owner=self.navigation_session
   self.switch_active=True;self.navigation_active=True
  try:return owner.prepare()
  finally:
   with self.startup_guard:self.switch_active=False;self.navigation_active=False
 def cancel_navigation(self):
  owner=self.navigation_session
  if owner is not None:owner.cancel()
 def finish_navigation(self):
  with self.startup_guard:
   if self.switch_active:raise AuthorityError('NAVIGATION_PREPARATION_BUSY')
   owner=self.navigation_session
   if owner is None:raise AuthorityError('NAVIGATION_OWNER_UNAVAILABLE')
   self.switch_active=True;self.navigation_active=True
  try:
   cleanup=owner.close();state=owner.snapshot()
   if state['state']!='CLOSED' or cleanup.get('cleanup_verified') is not True:
    raise AuthorityError('NAVIGATION_RETIREMENT_UNCONFIRMED')
   receipt=dict(schema_version=1,navigation_session_id=state['navigation_session_id'],
       mapping_session_id=state['mapping_session_id'],state='CLOSED',cleanup=cleanup,snapshot=state)
   path=self.root/('navigation_retirement_'+state['navigation_session_id']+'.json')
   write_json(path,receipt)
   with self.startup_guard:self.navigation_retirement=receipt
   return copy.deepcopy(cleanup)
  finally:
   with self.startup_guard:self.switch_active=False;self.navigation_active=False
 def mapping_confirmation(self,startup):
  owner=self.mapping_preparation
  if owner is None:raise RuntimeError('zero-only mapping preparation owner not attached')
  return owner.confirmation(startup)
 def _event(self,kind,**data):
  with (self.root/'events.jsonl').open('a') as f:f.write(json.dumps({'time':time.time(),'kind':kind,**data},ensure_ascii=False)+'\n')
 def external(self):
  groups={v['process'].pid for v in self.children.values()}
  if self.mapping_preparation is not None:
   snapshot=self.mapping_preparation.snapshot();pid=snapshot['registered_process_id']
   if snapshot['unresolved'] and type(pid) is int and pid>1:groups.add(pid)
  if self.navigation_session is not None:
   snapshot=self.navigation_session.snapshot();pid=snapshot['registered_process_id']
   if snapshot['unresolved'] and type(pid) is int and pid>1:groups.add(pid)
  return [p for p in self.scan() if p['group'] not in groups]
 def status(self):
  progress=self.startup
  if progress is not None:return dict(progress)
  with self.lock:
   items={}
   for name,row in self.children.items():
    p=row['process'];code=p.poll();items[name]={'pid':p.pid,'running':code is None,'exit_code':code,'log':str(row['path']),'started_unix_s':row.get('started_unix_s',0),'launch_receipt':row.get('launch_receipt')}
   failed=[name for name,row in items.items() if not row['running']]
   mapping=self.mapping_preparation.snapshot() if self.mapping_preparation is not None else None
   navigation=self.navigation_session.snapshot() if self.navigation_session else None
   navigation_pending=bool(navigation and navigation['state']=='CLOSED' and self._navigation_pending())
   mapping_error=(navigation.get('reason_code') if navigation else None) or (mapping.get('reason_code') if mapping else None)
   handoff_pending=bool(mapping and mapping['state']=='CLOSED' and mapping['ticket'] is not None and self.mapping_retirement is None)
   return {'mode':self.mode,'components':items,'mapping_preparation':mapping,'navigation_session':navigation,
    'navigation_retirement':copy.deepcopy(self.navigation_retirement),'navigation_handoff_pending':navigation_pending,
    'mapping_retirement':copy.deepcopy(self.mapping_retirement),'mapping_handoff_pending':handoff_pending,
    'external_processes':self.external(),'error':self.error or mapping_error,
    'state':'degraded' if failed or self.error or mapping_error else 'navigation_handoff_pending' if navigation_pending
      else 'mapping_handoff_pending' if handoff_pending else 'preparing_navigation' if navigation and navigation['unresolved']
      else 'preparing_mapping' if mapping and mapping['unresolved'] else 'services_started' if items else 'standby',
    'motion_submitted':False,'note':'进程运行不代表定位或设备就绪；请检查就绪并核对RViz'}
 def _wait_ready(self,name,mode,check_kind=None):
  kind=check_kind or name+'_startup'
  deadline=self.clock()+(30.0 if kind=='stack_post_vision' else self.startup_limits[name]);last_issues=['等待首次就绪检查']
  began=self.clock();self._event('component_waiting',component=name,check_kind=kind)
  while self.clock()<deadline:
   self._check_cancelled()
   p=self.children[name]['process']
   if p.poll() is not None:raise RuntimeError(name+'启动进程已退出；查看组件日志')
   items={k:{'pid':v['process'].pid,'running':v['process'].poll() is None,'log':str(v['path']),'started_unix_s':v['started_unix_s']} for k,v in self.children.items()}
   self.startup={'mode':self.mode,'requested_mode':mode,'components':items,'external_processes':self.external(),'error':None,'state':'starting','motion_submitted':False,'note':('正在复核视觉启动后的导航稳定性' if kind=='stack_post_vision' else '正在等待导航安全就绪' if name=='stack' else '正在等待新鲜识别结果')+'；'+ '；'.join(last_issues)}
   check=self.probe(kind)
   self._check_cancelled()
   if p.poll() is not None:raise RuntimeError(name+'在就绪检查期间退出；不会继续启动后续组件')
   if kind=='stack_post_vision' and self.children['vision']['process'].poll() is not None:raise RuntimeError('视觉在导航复核期间退出')
   if not isinstance(check,dict):raise RuntimeError(name+'就绪检查返回格式无效')
   if check.get('ready') is True and self.clock()<deadline:
    self.children[name]['startup_check']=check
    self._event('component_ready',component=name,check_kind=kind,elapsed_s=round(self.clock()-began,3),checked_unix_s=check.get('checked_unix_s'),telemetry=check.get('telemetry'))
    return
   last_issues=[str(x) for x in check.get('issues',[])] or ['检查通过但完成时已超过等待时限' if check.get('ready') is True else '未返回就绪状态']
   self.sleep(.25)
  raise RuntimeError(name+'启动就绪超时：'+'；'.join(last_issues)+'；未提交运动，未自动重启')
 def cancel_startup(self):
  with self.startup_guard:
   if self.navigation_active and self.navigation_session is not None:
    self.navigation_session.cancel();return True
   # RESERVED is already an owned attempt even while the coordinator is
   # waiting for input facts and Runtime.prepare_mapping has not been called.
   reserved=(self.mapping_preparation is not None
             and self.mapping_preparation.snapshot()['state']=='RESERVED')
   if not self.switch_active and not reserved:return False
   owner=self.mapping_preparation if self.mapping_active or reserved else None
   if owner is None:self.startup_cancel.set();return True
  # Context invalidation can invoke authority revocation. Do not hold the
  # transition lock over that callback or block preparation's finally block.
  owner.cancel();return True
 def _check_cancelled(self):
  if self.startup_cancel.is_set() or (self.parent_cancel is not None and self.parent_cancel.is_set()):raise RuntimeError('运行模式准备已取消；已启动组件保留，请检查状态后正常关闭')
 def _stop(self,name):
  row=self.children[name];p=row['process'];code=p.poll()
  # Once the session leader is gone, its numeric PID/PGID is no longer enough
  # to prove that a surviving group is ours: the number may have been reused.
  # Do not signal or adopt it; require an explicit maintenance investigation.
  if code is not None and self.alive(p.pid):
   raise RuntimeError(name+'启动进程已退出但同号进程组仍存在，身份无法确认；保留记录，需人工排查')
  if self.alive(p.pid):
   try:self.signal_group(p.pid,signal.SIGINT)
   except ProcessLookupError:pass # Group exited between the check and signal.
   end=time.monotonic()+15
   while time.monotonic()<end:
    p.poll()
    if not self.alive(p.pid):break
    time.sleep(.1)
   if self.alive(p.pid):raise RuntimeError(name+'未正常退出，保留日志及占用；不会强杀或启动替代进程')
  row['log'].close();del self.children[name];self._event('component_stopped',component=name)
 def switch(self,mode,cancel_event=None):
  if mode not in MODES:raise ValueError('未知模式')
  with self.lock:
   with self.startup_guard:
    if self.switch_active:raise RuntimeError('运行模式准备正在进行')
    if self._navigation_pending():
     raise RuntimeError('导航会话尚未完成清理交接；保留原所有者')
    if self.mapping_preparation is not None and self.mapping_preparation.snapshot()['unresolved']:
     raise RuntimeError('新图准备进程尚未完成交接；请先取消并核实清理')
    if (self.mapping_preparation is not None and self.mapping_preparation.snapshot()['ticket'] is not None
        and self.mapping_retirement is None and mode not in ('standby','maintenance')):
     raise RuntimeError('新图上下文及清理记录尚未完成交接')
    self.startup_cancel.clear();self.switch_active=True;self.parent_cancel=cancel_event
   try:return self._switch(mode)
   finally:
    with self.startup_guard:self.switch_active=False;self.parent_cancel=None
    self.startup=None
 def _switch(self,mode):
   self._check_cancelled()
   external=self.external()
   if external:raise RuntimeError('检测到非本管理器启动的机器人/遥控进程，请先在原终端正常退出：'+', '.join(f"{x['name']}({x['pid']})" for x in external))
   wanted=MODES[mode]
   # Even camera-only changes are refused while an independent CLI owns motion.
   if 'stack' in self.children and self.children['stack']['process'].poll() is not None and not self.alive(self.children['stack']['process'].pid):
    self._stop('stack')
   if 'stack' in self.children:
    check=self.probe('transition')
    self._check_cancelled()
    if not check.get('ready'):raise RuntimeError('暂不能切换模式：'+'；'.join(check.get('issues',[])))
   self.error=None
   try:
    for name in list(reversed(self.children)):
     self._check_cancelled()
     if name not in wanted or self.children[name]['process'].poll() is not None:self._stop(name)
    for name in wanted:
     self._check_cancelled()
     if name in self.children:
      self._wait_ready(name,mode);continue
     path=self.root/(name+'_'+str(time.time_ns())+'.log');log=path.open('wb')
     command=['bash',str(self.launcher),name];receipt=path.with_suffix('.launch.json')
     try:
      names=['tools/object_search.sh','config/robot_policy.json']+(['tools/camera/nav2_object_search.yaml'] if name=='stack' else ['tools/camera/d455.yaml','tools/camera/start_object_vision.sh','tools/camera/start_detection.sh','tools/camera/start_d455_preview.sh'])
      transport=os.environ.get('ROSDEMO_VISION_TRANSPORT','udp') if name=='vision' else None
      if name=='vision':
       if transport not in ('udp','shm'):raise ValueError('ROSDEMO_VISION_TRANSPORT must be udp or shm')
       names+=['tools/camera/transport.sh','tools/camera/fastdds_vision_shm.xml' if transport=='shm' else 'src/rosdemo_navigation/config/fastdds_udp.xml']
      hashes,errors=file_records(ROOT,names)
      write_json(receipt,{'schema_version':1,'created_unix_s':time.time(),'component':name,'argv':command,'vision_transport':transport,'file_sha256':hashes,'read_errors':errors,'selected_environment':environment_fingerprint(self.root.parent) if name=='stack' else None,'effective_ros_parameters_verified':False,'note':'启动入口及磁盘配置证据；shell/launch仍可能覆盖ROS参数，不是运行参数dump。'})
      # Linearize cancellation against process creation: once cancellation
      # returns, no later component may sneak through a check/spawn gap.
      with self.startup_guard:
       self._check_cancelled()
       p=self.spawn(command,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,env=dict(os.environ))
     except Exception:log.close();raise
     self.children[name]={'process':p,'log':log,'path':path,'started_unix_s':time.time(),'launch_receipt':str(receipt)};self._event('component_started',component=name,pid=p.pid)
     self._wait_ready(name,mode)
    if mode=='search':self._wait_ready('stack',mode,'stack_post_vision')
    with self.startup_guard:
     self._check_cancelled();self.mode=mode;self.switch_active=False
    self._event('mode_selected',mode=mode)
   except Exception as e:self.error=str(e);self._event('transition_failed',error=self.error);raise
   return self.status()
 def close(self):
  # Called only after the task owner has finished cancellation.
  with self.startup_guard:
   if self.navigation_active or self._navigation_pending():
    raise RuntimeError('导航会话清理未确认；保留原句柄')
   if self.mapping_active:raise RuntimeError('新图准备调用仍在进行；保留原句柄')
  if self.mapping_preparation is not None and self.mapping_preparation.snapshot()['unresolved']:
   raise RuntimeError('新图准备进程清理未确认；保留原句柄')
  if self.children:self.switch('standby')
