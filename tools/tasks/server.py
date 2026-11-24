#!/usr/bin/env python3
"""Small LAN UI/API; authenticates API commands, exposes no shell interface."""
import argparse,contextlib,copy,fcntl,functools,json,os,secrets,signal,threading,time,subprocess,sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from task_manager import Manager,Conflict,PreparationPending
from http_limits import BoundedHTTPServer,HeaderDeadlineReader
from voice_bridge import VoiceBridge,VoiceBusy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from runtime.manager import Runtime
from framework.policy import POLICY,snapshot as policy_snapshot
from framework.contracts import SKILLS,proposal
from framework.system_status import collect
from framework.world import snapshot as world_snapshot
from framework.announcements import Queue
from framework.places import Places
from map_catalog import MapCatalog
from framework.readiness import summarize,map_identity_issue,search_startup_issue
from framework.readiness_diagnostics import record_failed_check
from framework.storage import StorageOverview
from framework.result_contract import CONTRACT
from framework.service_identity import ServiceIdentity
from framework.config_inventory import inventory as config_inventory
from framework.task_metrics import summarize as task_metrics
from framework.resource_trend import ResourceTrend
from framework.diagnostic_report import build_report
from framework.lifecycle import stop_ack_required
from framework.schema_v1 import validate_owner_nonce

def submit_task(manager,payload):
 # The ownership-bound Action handoff is still an internal experiment.  Do
 # not let HTTP callers bypass the bridge capability check by posting the
 # nonce directly; existing receipt/cancel endpoints remain available.
 if 'owner_nonce' in payload:raise ValueError('归属绑定的任务提交尚未开放')
 return manager.start(payload)

def require_completed_map_evidence(payload,result):
 # Historical or damaged records are not trusted merely because a string or
 # integer is truthy.  The operator confirmation is a separate fact.
 if (payload.get('same_pose_confirmed') is not True or
     result.get('saved') is not True or result.get('stopped_verified') is not True):
  raise Conflict('需要地图已保存、停车已确认，且确认小车未移动')

from speech_output import SpeechOutput
from service_diagnostics import ServiceDiagnostics,ManagerBusy,poll_manager
from framework.state_writer_lease import StateWriterLease,StateWriterConflict

DIAGNOSTIC_ROUTES={
 '/api/v1/status','/api/v1/requests/status','/api/v1/events','/api/v1/runtime',
 '/api/v1/runtime/check','/api/v1/runtime/mode','/api/v1/preflight',
 '/api/v1/preparation/cancel','/api/v1/requests/revoke','/api/v1/tasks','/api/v1/cancel',
 '/api/v1/environment/select-map','/api/v1/environment/use-completed-map',
 '/api/v1/world','/api/v1/world/places','/api/v1/history','/api/v1/photo',
 '/api/v1/task-metrics','/api/v1/announcements','/api/v1/service-diagnostics',
 '/api/v1/diagnostic-report'}

# Bounds an idle socket read or write, not an application's processing time.
# This does not limit the number of connections or stop slow-drip clients.
CLIENT_SOCKET_IDLE_TIMEOUT_S=5.0
# A sender that drips one byte before every idle timeout must not hold a
# request body indefinitely. This bound does not cover headers, processing,
# response time, connection counts or the availability of cancellation.
CLIENT_BODY_READ_DEADLINE_S=5.0

def request_content_length(headers):
 lengths=headers.get_all('Content-Length',[])
 if len(lengths)!=1 or headers.get_all('Transfer-Encoding',[]):raise ValueError('请求正文格式无效')
 value=lengths[0]
 if not value.isascii() or not value.isdecimal() or len(value)>4:raise ValueError('请求大小无效')
 length=int(value)
 if not 0<length<=4096:raise ValueError('请求大小无效')
 return length

def read_request_body(stream,connection,length,deadline_s=CLIENT_BODY_READ_DEADLINE_S):
 """Read exactly one bounded body under an absolute monotonic deadline."""
 deadline=time.monotonic()+deadline_s
 chunks=[];remaining=length
 try:
  while remaining:
   seconds=deadline-time.monotonic()
   if seconds<=0:raise TimeoutError('请求正文接收超时')
   connection.settimeout(min(seconds,CLIENT_SOCKET_IDLE_TIMEOUT_S))
   chunk=stream.read1(remaining)
   if time.monotonic()>=deadline:raise TimeoutError('请求正文接收超时')
   if not chunk:raise ValueError('请求正文不完整')
   chunks.append(chunk);remaining-=len(chunk)
  return b''.join(chunks)
 finally:
  # Preserve the original read failure if the peer/socket was closed meanwhile.
  try:connection.settimeout(CLIENT_SOCKET_IDLE_TIMEOUT_S)
  except OSError:pass

def uncertain_task_response(error,code):
 # This response describes the observation, not the prior task's outcome.
 # In particular, a timed-out submit can already have reached the executor.
 return {'error':str(error),'code':code,'task_outcome':'unknown',
         'motion_submitted':None,'stopped_verified':None,
         'message':'当前无法确认任务是否启动或车辆是否停稳；请使用原请求编号查询，勿重复提交。'}

class ReadinessCache:
 """Display-only cache; a transition invalidates checks begun before or during it."""
 def __init__(self):
  self._lock=threading.Lock();self._generation=0;self._transitions=0;self._value={}
 def probe_generation(self):
  with self._lock:return self._generation
 def read(self):
  with self._lock:return copy.deepcopy(self._value)
 def publish(self,value,generation,on_publish=None):
  with self._lock:
   if self._transitions or generation!=self._generation:return False
   self._value=copy.deepcopy(value)
  # Diagnostic I/O is historical evidence only. Never hold the cache lock
  # across it: status and a subsequent transition must remain responsive.
  if on_publish:on_publish(value)
  return True
 @contextlib.contextmanager
 def transition(self):
  with self._lock:
   self._generation+=1;self._transitions+=1;self._value={}
  try:yield
  finally:
   with self._lock:
    self._generation+=1;self._transitions-=1;self._value={}

def startup_message(port,token,redact=False):
 if redact:return f'任务网页已监听端口 {port}；在本机执行 runtime.sh url 查看完整地址。'
 return f'任务网页：http://192.168.43.3:{port}/#token={token}'

def shutdown_task_and_speech(manager,speech,voice=None):
 # Stopping a TTS child or waiting for audio cooldown must never delay the
 # manager's cancellation request. The speech stop request itself is nonblocking.
 speech.request_stop()
 if voice is not None:voice.request_stop()
 try:manager.shutdown()
 finally:
  try:
   if voice is not None:voice.close()
  finally:speech.close()

def main():
 p=argparse.ArgumentParser();p.add_argument('--host',default='0.0.0.0');p.add_argument('--port',type=int,default=8083);p.add_argument('--show-url',action='store_true');p.add_argument('--redact-startup-token',action='store_true');p.add_argument('--state-dir',type=Path,default=Path.home()/'rosdemo_tasks');a=p.parse_args()
 if a.show_url:
  key=a.state_dir/'access_token'
  if not key.exists():raise SystemExit('请先启动网页服务')
  print(f'http://192.168.43.3:{a.port}/#token={key.read_text().strip()}');return
 a.state_dir.mkdir(parents=True,exist_ok=True)
 try:state_lease=StateWriterLease(a.state_dir)
 except (OSError,StateWriterConflict) as exc:raise SystemExit('任务网页已运行，或状态写入锁无法核对：'+type(exc).__name__)
 # Raw descriptors are deliberately held until process exit, including when
 # daemon HTTP workers outlive main() shutdown. Never unlink this lock.
 service_identity=ServiceIdentity()
 keyfile=a.state_dir/'access_token'
 if not keyfile.exists():
  fd=os.open(keyfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
  with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(32))
 token=keyfile.read_text().strip();manager=Manager(a.state_dir,Path.home()/'rosdemo_photos',Path(__file__).resolve().parents[1]/'object_search.sh',require_localization_context=True,preexec_gate=True)
 def verify_writer():
  try:state_lease.verify()
  except StateWriterConflict:
   manager.recovery_error={'code':'TASK_WRITER_UNVERIFIED','message':'状态目录或写入锁无法核对；已禁止新任务，请保留原记录并现场确认停车。'}
   raise Conflict(manager.recovery_error['message'])
 manager.writer_verifier=verify_writer
 diagnostics=ServiceDiagnostics(DIAGNOSTIC_ROUTES)
 manager.service_instance={'instance_id':service_identity.instance,'started_unix_s':service_identity.started,'scope':'task_web_service_only'}
 check_cache=ReadinessCache();diagnostic_lock=threading.Lock();announcement_queue=Queue();places=Places(a.state_dir/'world')
 def read_check():
  return check_cache.read()
 def store_check(value,generation):
  def record(row):
   with diagnostic_lock:record_failed_check(a.state_dir/'diagnostics'/'readiness_failures.json',row)
  check_cache.publish(value,generation,record)
 def _readiness(task):
  generation=check_cache.probe_generation()
  if task not in ('find_bottle','find_object','map_room','resume_search','return_home','transition','stack_startup','vision_startup','stack_post_vision'):raise ValueError('未知任务')
  issue=search_startup_issue(runtime.status(),task) if task in ('find_bottle','find_object','resume_search') else None
  if issue:
   value={'ready':False,'issues':[issue],
          'task':task,'checked_unix_s':time.time(),'motion_submitted':False}
   store_check(value,generation);return value
  try:
   result=subprocess.run(['bash',str(manager.launcher),'preflight','--task',task],capture_output=True,text=True,timeout=14 if task=='stack_post_vision' else 10)
   if result.returncode:raise RuntimeError('就绪探针失败，请检查日志或ROS环境')
   value=json.loads(result.stdout)
   if not isinstance(value,dict) or not isinstance(value.get('ready'),bool) or not isinstance(value.get('issues'),list):raise ValueError('就绪探针返回格式错误')
   if task not in ('map_room','transition','stack_startup','vision_startup','stack_post_vision'):
    pointer=a.state_dir/'search_environments/active.txt'
    if pointer.exists():
     try:
      folder=Path(pointer.read_text().strip());env=json.loads((folder/'environment.json').read_text());manifest=json.loads((folder/'manifest.json').read_text())
      issue=map_identity_issue({'map_prefix':env['map_prefix'],'sha256':manifest['files']['.pgm']['sha256'],'files':manifest['files']},value.get('loaded_map'))
     except (OSError,ValueError,KeyError):issue='所选地图配置无法读取，请重新选择地图'
     if issue:value['ready']=False;value.setdefault('issues',[]).append(issue)
   store_check(value,generation);return value
  except (subprocess.TimeoutExpired,ValueError,RuntimeError,OSError) as e:
   value={'ready':False,'issues':[str(e)],'task':task,'checked_unix_s':time.time(),'motion_submitted':False}
   store_check(value,generation);return value
 def readiness(task):
  with diagnostics.measure_probe():return _readiness(task)
 runtime=Runtime(a.state_dir/'runtime',manager.launcher,readiness)
 def runtime_status():
  state=runtime.status();state['readiness']=summarize(state,read_check());state['service_identity']=service_identity.snapshot()
  if manager.recovery_error:state['readiness']={'state':'maintenance_required','message':manager.recovery_error['message']};state['maintenance_required']=True
  return state
 catalog=MapCatalog(Path.home()/'rosdemo_room_sessions',a.state_dir/'map_labels.json');storage=StorageOverview();resource_trend=ResourceTrend()
 def select_saved_map(payload):
  with diagnostics.manager_lock(manager.lock):
   manager.ensure_accepting()
   manager.poll();current=manager.current or {}
   if manager.process is not None or stop_ack_required(manager.current) or manager.motion_ownership.inspect()['state']!='free':raise Conflict('请先结束任务、确认停车并释放运动所有权')
   row,pose=catalog.selection(payload)
   # Validate hashes and coordinate semantics before stopping existing services.
   from prepare_environment import prepare
   prepare(json.loads(Path(row['saved_metadata']).read_text()),pose)
   if runtime.children or runtime.external():raise Conflict('请先切换到待机，正常停止定位和相机，再选择历史地图')
   with check_cache.transition():
    proc=subprocess.run(['bash',str(manager.launcher),'prepare-map','--saved',row['saved_metadata'],'--initial-pose',*[str(x) for x in pose]],capture_output=True,text=True,timeout=30)
    if proc.returncode:raise ValueError((proc.stderr or proc.stdout)[-1200:])
   return {'map_id':row['id'],'motion_submitted':False,'message':'地图配置已选择，尚未启动设备。请选择定位导航准备，并在RViz核对位置及朝向后再发任务。'}
 def task_readiness(task):
  if runtime.mode=='maintenance':return {'ready':False,'issues':['维护模式不接受运动任务，请先明确选择所需任务模式']}
  if task=='map_room' and runtime.children:
   try:
    with check_cache.transition():runtime.switch('mapping',cancel_event=manager.preparation_cancel)
   except RuntimeError as e:raise Conflict(str(e))
  return readiness(task)
 manager.preflight=task_readiness
 def switch_mode(mode):
  # Same lock as task submission, so transition cannot overlap a new task.
  with diagnostics.manager_lock(manager.lock):
   manager.ensure_accepting()
   manager.poll()
   current=manager.current or {}
   if manager.process is not None or stop_ack_required(manager.current) or manager.motion_ownership.inspect()['state']!='free':raise Conflict('请先结束任务、确认停车并释放运动所有权，再切换运行模式')
   try:
    with check_cache.transition():state=runtime.switch(mode)
    return state
   except RuntimeError as e:raise Conflict(str(e))
 def prepare_completed_map(payload):
  with diagnostics.manager_lock(manager.lock):
   manager.ensure_accepting()
   manager.poll();current=manager.current or {};result=current.get('result') or {}
   if manager.process is not None or current.get('id')!=payload.get('task_id') or current.get('task')!='map_room':raise Conflict('只能选择当前已结束的建图任务')
   if manager.motion_ownership.inspect()['state']!='free':raise Conflict('运动所有权尚未释放，请先核对停车和相关进程')
   require_completed_map_evidence(payload,result)
   saved=Path(result['session_directory'])/'latest_saved.json'
   try:
    from prepare_environment import prepare
    metadata=json.loads(saved.read_text())
    if metadata.get('pose_fresh_at_save') is not True:raise ValueError('保存位置不新鲜，请提供定位初值')
    prepare(metadata,metadata.get('last_pose'))
    with check_cache.transition():
     runtime.switch('mapping')
     proc=subprocess.run(['bash',str(manager.launcher),'prepare-map','--saved',str(saved),'--same-pose'],capture_output=True,text=True,timeout=30)
     if proc.returncode:raise RuntimeError((proc.stderr or proc.stdout)[-1200:])
     state=runtime.switch('localization')
   except (RuntimeError,subprocess.TimeoutExpired) as e:raise Conflict(str(e))
   return {'runtime':state,'motion_submitted':False,'message':'本轮地图已选择，定位以暂停状态启动；核对RViz后再寻物'}
 page=Path(__file__).with_name('index.html').read_bytes();voice=VoiceBridge()
 speech=SpeechOutput(manager,voice.lock,enabled=POLICY['feedback']['speech_output_enabled'],audio=voice.audio);speech.start()
 assets={'/assets/task.js':(Path(__file__).with_name('task.js').read_bytes(),'text/javascript; charset=utf-8'),'/assets/task.css':(Path(__file__).with_name('task.css').read_bytes(),'text/css; charset=utf-8')}
 def observe_request(method):
  def decorate(fn):
   @functools.wraps(fn)
   def wrapper(handler):
    path=urlsplit(handler.path).path
    diagnostics.begin(method,path)
    budget=handler.server.handler_budget(method,path)
    acquired=False
    try:
     acquired=budget.acquire(blocking=False)
     if not acquired:
      handler.close_connection=True
      return handler.respond(503,{'error':'请求处理繁忙，请保留原请求编号并查询状态','code':'HTTP_CAPACITY_BUSY','task_outcome':'unknown','stopped_verified':None})
     return fn(handler)
    finally:
     if acquired:budget.release()
     diagnostics.end()
   return wrapper
  return decorate
 class Handler(BaseHTTPRequestHandler):
  def setup(self):
   super().setup()
   self.connection.settimeout(CLIENT_SOCKET_IDLE_TIMEOUT_S)
   self.rfile=HeaderDeadlineReader(self.rfile,self.connection,idle_timeout_s=CLIENT_SOCKET_IDLE_TIMEOUT_S)
  def parse_request(self):
   result=super().parse_request()
   self.rfile.finish_headers()
   self.connection.settimeout(CLIENT_SOCKET_IDLE_TIMEOUT_S)
   return result
  def handle_one_request(self):
   try:super().handle_one_request()
   except ValueError:self.close_connection=True
  def log_message(self,*args):pass
  def respond(self,code,body,kind='application/json; charset=utf-8'):
   raw=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
   try:
    self.send_response(code);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.end_headers()
    self.wfile.write(raw)
    diagnostics.response(code)
   except OSError:
    # A disconnected or stalled client cannot tell whether the handler ran.
    # Record the response outcome as unknown, never as an unsubmitted task.
    diagnostics.response(None);self.close_connection=True
  def authorized(self):return secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+token)
  @observe_request('GET')
  def do_GET(self):
   url=urlsplit(self.path)
   if url.path=='/':return self.respond(200,page,'text/html; charset=utf-8')
   if url.path in assets:return self.respond(200,*assets[url.path])
   if not self.authorized():return self.respond(401,{'error':'需要访问口令，请使用启动终端显示的完整网址'})
   try:
    if url.path=='/api/v1/voice/info':
     info=voice.info();info['speech_output']=speech.status();return self.respond(200,info)
    if url.path=='/api/v1/bridge-capabilities':return self.respond(200,{'schema_version':1,'scoped_preparation_cancel':True,'start_deadline_monotonic':True,'local_task_owner':True,'motion_submitted':False})
    if url.path=='/api/v1/history':
     with diagnostics.manager_lock(manager.lock,timeout=.15):history=manager.history()
     return self.respond(200,{'tasks':history})
    if url.path=='/api/v1/task-metrics':
     with diagnostics.manager_lock(manager.lock,timeout=.15):
      current=manager.status()['current'];rows=manager.history()
     return self.respond(200,task_metrics(([current] if current else [])+rows))
    if url.path=='/api/v1/maps':return self.respond(200,{'maps':catalog.entries()})
    if url.path=='/api/v1/storage':return self.respond(200,storage.collect())
    if url.path=='/api/v1/configuration/sources':return self.respond(200,config_inventory())
    if url.path=='/api/v1/maps/preview':return self.respond(200,catalog.preview(parse_qs(url.query).get('id',[''])[0]),'image/png')
    if url.path=='/api/v1/world/places':return self.respond(200,{'places':places.rows(),'used_for_object_search':False})
    if url.path=='/api/v1/skills':return self.respond(200,{'skills':SKILLS,'targets':POLICY['search']['supported_targets'],'contract':CONTRACT,'automatic_plan_execution':False})
    if url.path=='/api/v1/policy':return self.respond(200,{'configuration':policy_snapshot(),'editable':False,'note':'修改配置需重启服务加载；本接口不修改运行策略'})
    if url.path=='/api/v1/system':
     data=collect();data['trend']=resource_trend.observe(data);return self.respond(200,data)
    if url.path=='/api/v1/world':
     with diagnostics.manager_lock(manager.lock,timeout=.15):current=manager.status()['current']
     return self.respond(200,world_snapshot(a.state_dir,current,read_check()))
    if url.path=='/api/v1/announcements':
     with diagnostics.manager_lock(manager.lock,timeout=.15):
      rows=announcement_queue.receive(manager.event_list(announcement_queue.last_sequence))
      # The cache can predate a failed terminal commit. Re-project both the
      # response and pending cache before exposing any terminal announcement.
      rows=manager.project_event_rows(rows)
      announcement_queue.pending=manager.project_event_rows(announcement_queue.pending)
     return self.respond(200,{'events':rows,'audio_enabled':speech.status()['enabled'],'speech_output':speech.status(),'recording':voice.listening})
    if url.path=='/api/v1/runtime':return self.respond(200,runtime_status())
    if url.path=='/api/v1/service-diagnostics':return self.respond(200,diagnostics.snapshot())
    if url.path=='/api/v1/diagnostic-report':
     with diagnostics.manager_lock(manager.lock,timeout=.15):
      state=manager.status();events=manager.event_list(0)[-100:]
     check=read_check();world=world_snapshot(a.state_dir,state['current'],check)
     report=build_report(runtime=runtime_status(),system=collect(),sensor_health=world['sensor_health'],current_task=state['current'],events=events,last_check=check,service_timing=diagnostics.snapshot())
     return self.respond(200,report)
    if url.path=='/api/v1/status':
     with diagnostics.manager_lock(manager.lock,timeout=.15):state=manager.status()
     state['service_instance_id']=service_identity.instance;state['observed_unix_s']=time.time()
     return self.respond(200,state)
    if url.path=='/api/v1/requests/status':
     with diagnostics.manager_lock(manager.lock,timeout=.15):state=manager.request_status(parse_qs(url.query).get('id',[''])[0])
     return self.respond(200,state)
    if url.path=='/api/v1/events':
     with diagnostics.manager_lock(manager.lock,timeout=.15):events=manager.event_list(int(parse_qs(url.query).get('after',['0'])[0]))
     return self.respond(200,{'events':events})
    if url.path=='/api/v1/photo':
     with diagnostics.manager_lock(manager.lock,timeout=.15):photo=manager.photo()
     return self.respond(200,photo.read_bytes(),'image/jpeg' if photo.suffix.lower() in ('.jpg','.jpeg') else 'image/png')
    return self.respond(404,{'error':'没有此接口'})
   except PreparationPending as e:return self.respond(503,uncertain_task_response(e,'REQUEST_STATUS_UNCERTAIN'))
   except ManagerBusy as e:return self.respond(503,uncertain_task_response(e,'TASK_STATUS_BUSY'))
   except FileNotFoundError:return self.respond(404,{'error':'所请求的数据文件尚不存在，请刷新状态或查看任务结果'})
   except ValueError as e:return self.respond(400,{'error':str(e)})
   except Exception as e:return self.respond(500,{'error':'读取数据失败：'+str(e)})
  @observe_request('POST')
  def do_POST(self):
   if not self.authorized():return self.respond(401,{'error':'需要访问口令'})
   # Authenticated stop requests target existing in-memory registrations.
   # Request their signal before any potentially stalled writer metadata I/O;
   # Manager persistence still verifies the writer after requesting the stop.
   if self.path not in ('/api/v1/cancel','/api/v1/preparation/cancel','/api/v1/requests/revoke'):
    try:verify_writer()
    except Conflict:pass  # maintenance below preserves explicit cancellation
   if manager.closing and self.path not in ('/api/v1/cancel','/api/v1/preparation/cancel'):
    return self.respond(503,{'error':'服务正在关闭，请等待退出后重新启动','code':'SERVICE_CLOSING'})
   origin=self.headers.get('Origin')
   if origin and origin!='http://'+self.headers.get('Host',''):return self.respond(403,{'error':'拒绝跨站请求'})
   if manager.recovery_error and self.path not in ('/api/v1/preparation/cancel','/api/v1/cancel'):return self.respond(409,{'error':manager.recovery_error['message'],'code':manager.recovery_error['code']})
   try:
    # Avoid ambiguous framing, including a proxy interpreting duplicate
    # Content-Length or a transfer encoding differently from this server.
    length=request_content_length(self.headers)
    payload=json.loads(read_request_body(self.rfile,self.connection,length))
    if not isinstance(payload,dict):raise ValueError('请求须为JSON对象')
    if self.path=='/api/v1/voice/listen':return self.respond(200,voice.listen())
    if self.path=='/api/v1/bridge/receipt':
     if set(payload)!={'request_id','owner_nonce'}:raise ValueError('归属查询需要请求编号和凭证')
     with diagnostics.manager_lock(manager.lock,timeout=.15):result=manager.owned_request_status(payload['request_id'],payload['owner_nonce'])
     return self.respond(200,result)
    if self.path=='/api/v1/requests/revoke':
     if set(payload)!={'request_id'}:raise ValueError('撤销只接受请求编号')
     manager.signal_unbound_preparation(payload['request_id'])
     with diagnostics.manager_lock(manager.lock,timeout=.15):result=manager.revoke_unaccepted_request(payload['request_id'])
     return self.respond(200,result)
    if self.path=='/api/v1/preparation/cancel':
     if set(payload)-{'request_id','owner_nonce'}:raise ValueError('取消准备参数无效')
     request_id=payload.get('request_id')
     if 'request_id' in payload and (not isinstance(request_id,str) or not 8<=len(request_id)<=100):raise ValueError('request_id无效')
     if 'owner_nonce' in payload and request_id is None:raise ValueError('凭证取消必须指定请求编号')
     if 'owner_nonce' in payload:validate_owner_nonce(payload['owner_nonce'])
     task_cancelled=manager.cancel_preparation(request_id,payload.get('owner_nonce'))
     # Runtime preparation has no request-scoped owner identity. Only an
     # unscoped operator cancellation may stop it; a matching task request is
     # not evidence that an independent mode transition belongs to that task.
     runtime_cancelled=runtime.cancel_startup() if request_id is None else False
     return self.respond(200,{'task_preparation_cancel_requested':task_cancelled,'runtime_preparation_cancel_requested':runtime_cancelled,'cancel_is_stop_proof':False,'motion_submitted':False})
    if self.path=='/api/v1/maps/annotations':return self.respond(200,catalog.annotate(payload))
    if self.path=='/api/v1/runtime/check':
     with diagnostics.manager_lock(manager.lock):
      manager.poll()
      if manager.process is not None:raise Conflict('任务进行中，请看任务状态；就绪检查只在空闲时执行')
      task=summarize(runtime.status(),{})['check_task']
      if task is None:raise ValueError('请先选择并准备一种任务模式')
      result=readiness(task)
     return self.respond(200,result)
    if self.path=='/api/v1/environment/select-map':return self.respond(200,select_saved_map(payload))
    if self.path=='/api/v1/environment/use-completed-map':return self.respond(200,prepare_completed_map(payload))
    if self.path=='/api/v1/world/places':
     with diagnostics.manager_lock(manager.lock):
      manager.poll()
      if manager.process is not None:raise Conflict('请等待任务结束后再保存位置')
      check=readiness('return_home')
      result=places.add(payload.get('name'),check,payload.get('position_confirmed'))
     return self.respond(200,result)
    if self.path=='/api/v1/plan':
     if set(payload)-{'action','target'}:raise ValueError('计划只接受action和target；不接受代码、坐标或自动执行参数')
     return self.respond(200,proposal(payload.get('action'),payload.get('target')))
    if self.path=='/api/v1/runtime/mode':return self.respond(200,switch_mode(payload.get('mode')))
    if self.path=='/api/v1/preflight':
     with diagnostics.manager_lock(manager.lock):
      manager.poll()
      if manager.process is not None:raise Conflict('任务进行中，请查看当前任务状态；就绪检查在空闲时执行')
      result=readiness(payload.get('task','find_bottle'))
     return self.respond(200,result)
    if self.path=='/api/v1/tasks':return self.respond(202,submit_task(manager,payload))
    if self.path=='/api/v1/acknowledge-stop':return self.respond(200,manager.acknowledge_stop(payload.get('task_id'),payload.get('stopped_confirmed'),payload.get('handoff_inspected')))
    if self.path=='/api/v1/cancel':
     if 'owner_nonce' in payload:validate_owner_nonce(payload['owner_nonce'])
     return self.respond(200,manager.cancel(payload.get('task_id'),payload.get('owner_nonce')))
    return self.respond(404,{'error':'没有此接口'})
   except TimeoutError:
    # A partial body may time out after authentication. Close without
    # pretending the command completed or trying another write to the socket.
    self.close_connection=True
   except PreparationPending as e:return self.respond(503,uncertain_task_response(e,'REQUEST_STATUS_UNCERTAIN'))
   except ManagerBusy as e:return self.respond(503,uncertain_task_response(e,'TASK_STATUS_BUSY'))
   except (Conflict,VoiceBusy) as e:return self.respond(409,{'error':str(e)})
   except (ValueError,TypeError) as e:return self.respond(400,{'error':str(e)})
   except Exception as e:return self.respond(500,{'error':str(e)})
 server=BoundedHTTPServer((a.host,a.port),Handler);server.timeout=.5
 poll_stop=threading.Event()
 poll_thread=threading.Thread(target=poll_manager,args=(manager,poll_stop,diagnostics),name='task-manager-poll',daemon=True)
 poll_thread.start()
 running=True
 def stop(*_):
  nonlocal running
  running=False
 signal.signal(signal.SIGINT,stop);signal.signal(signal.SIGTERM,stop)
 print(startup_message(a.port,token,a.redact_startup_token),flush=True)
 print('启动网页不会启动相机、底盘或搜索。关闭浏览器不取消任务；Ctrl+C关闭服务会请求取消所属任务。',flush=True)
 try:
  while running:server.handle_request()
 finally:
  poll_stop.set()
  shutdown_task_and_speech(manager,speech,voice)
  poll_thread.join(timeout=1)
  if manager.process is None:
   try:runtime.close()
   except RuntimeError as e:print('运行服务退出未完成：'+str(e),flush=True)
  server.server_close()
if __name__=='__main__':main()
