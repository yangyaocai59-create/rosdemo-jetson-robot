"""Single-task orchestration. No ROS velocity publisher, queue, or automatic retry."""
import json,os,signal,subprocess,threading,time,uuid,fcntl,copy,math,hashlib,hmac,re
from collections import deque
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'camera'))
from search_result import describe
from framework.policy import POLICY,target_name
from framework.contracts import classify,proposal
from framework.evidence import fingerprint
from mapping_adapter import outcome as mapping_outcome, mapping_error
from framework.task_summary import summary as task_summary
from framework.result_contract import normalize as normalize_result,validate_terminal
from framework.executor_status import inspect_status
from framework.schema_v1 import validate_legacy_task_request,validate_task_event,validate_owner_nonce
from framework.lifecycle import stop_ack_required,project_task
from framework.motion_ownership import MotionOwnership,OwnershipConflict
from framework.persistence import write_json,append_json
from framework.power_status import assess as assess_power
from framework.live_telemetry import accept as accept_task_live
from framework.launch_permit import LaunchPermit
from framework.localization_session import make_start_context,LocalizationSessionError
from framework.map_bundle import verify_recovery_bundle,MapBundleError

class Conflict(Exception):pass
class PreparationPending(Exception):pass
class TerminalRecoveryPending(Exception):pass
class RecoveryWritePending(Exception):pass
MAX_REVOKED_REQUESTS=10000

def _validate_request_id(value):
 if not isinstance(value,str) or not 8<=len(value)<=100:raise ValueError('request_id长度须为8至100')
 return value

def _owner_digest(nonce):
 validate_owner_nonce(nonce)
 return hashlib.sha256(nonce.encode('ascii')).hexdigest()

class Manager:
 def __init__(self,root,photos,launcher,spawn=subprocess.Popen,preflight=None,*,gate_factory=None,require_localization_context=False,preexec_gate=None,execution_guard=None):
  if gate_factory is not None and spawn is subprocess.Popen:raise ValueError('gate factory injection is limited to injected test spawners')
  if preexec_gate is not None and type(preexec_gate) is not bool:raise ValueError('preexec_gate must be boolean')
  self.preexec_gate=(spawn is subprocess.Popen) if preexec_gate is None else preexec_gate
  if execution_guard is not None:
   if not self.preexec_gate:raise ValueError('execution authority requires the supported launch barrier')
   if not all(callable(getattr(execution_guard,name,None)) for name in ('prepare','before_permit','revoke','cancel_preparation','finish','commit_release','snapshot')):raise ValueError('invalid trusted execution guard')
  self.execution_guard=execution_guard;self.execution_guard_error=None
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
  self.photos=Path(photos).resolve();self.photos.mkdir(parents=True,exist_ok=True)
  self.require_localization_context=require_localization_context
  self.preflight=preflight;self.launcher=Path(launcher);self.spawn=spawn;self._gate_factory=LaunchPermit if gate_factory is None else gate_factory;self.lock=threading.RLock();self.process=None;self.log=None
  self.current=None;self.requests={};self.request_payloads={};self.request_owners={};self.revoked_requests=set();self.events=[];self.sequence=0;self.service_instance=None;self.recovery_error=None;self.last_executor_stamp=None
  self.uncertain_terminal_task_id=None
  self.preparation_guard=threading.RLock();self.preparation_cancel=None;self.preparation_request_id=None;self.preparation_owner_digest=None;self.preparation_process=None;self.preparation_signal=None;self.preparation_gate=None;self.active_bound_submission=None
  self.motion_ownership=MotionOwnership(self.root);self.preparation_reservation=None;self.preparation_info=None
  self.closing=False
  try:
   recovery_snapshot=(self.root/'manager.json').read_bytes()
   saved=json.loads(recovery_snapshot.decode('utf-8'))
   if not isinstance(saved,dict) or 'current' not in saved:raise ValueError('状态结构无效')
   item=saved['current']
   if item is not None:
    if not isinstance(item,dict) or not all(isinstance(item.get(k),str) for k in ('id','state','task')):raise ValueError('任务结构无效')
    if item.get('result') is not None:validate_terminal(item['result'],item['id'])
   for field in ('requests','request_payloads'):
    values=saved.get(field,{})
    if not isinstance(values,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in values.items()):raise ValueError('请求索引结构无效')
   owners=saved.get('request_owners',{})
   if not isinstance(owners,dict) or any(k not in saved.get('requests',{}) or not isinstance(v,str) or not re.fullmatch(r'[0-9a-f]{64}',v) for k,v in owners.items()):raise ValueError('请求归属索引结构无效')
   revoked=saved.get('revoked_requests',[])
   if not isinstance(revoked,list) or len(revoked)>MAX_REVOKED_REQUESTS or any(not isinstance(k,str) or not 8<=len(k)<=100 for k in revoked) or len(set(revoked))!=len(revoked) or any(k in saved.get('requests',{}) for k in revoked):raise ValueError('撤销请求索引结构无效')
   seq=saved.get('sequence',0)
   if isinstance(seq,bool) or not isinstance(seq,int) or seq<0:raise ValueError('事件序号无效')
   self.current=saved['current'];self.requests=saved.get('requests',{});self.request_payloads=saved.get('request_payloads',{});self.request_owners=owners;self.revoked_requests=set(revoked)
   self.sequence=saved.get('sequence',0)
  except FileNotFoundError:pass
  except (OSError,ValueError,TypeError,KeyError) as exc:
   self.recovery_error={'code':'TASK_STATE_UNREADABLE','file':str(self.root/'manager.json'),'error_type':type(exc).__name__,'message':'任务记录无法读取，已进入只读维护；保留原文件，禁止提交任务及启动设备。停车状态需现场确认。'}
  if not self.recovery_error:
   try:os.lstat(self.root/'recovery_write_pending.json')
   except FileNotFoundError:pass
   except OSError as exc:
    self.recovery_error={'code':'TASK_RECOVERY_WRITE_UNCERTAIN','file':str(self.root/'recovery_write_pending.json'),'error_type':type(exc).__name__,'message':'无法核对恢复写入标记，已进入只读维护；保留运动所有权，停车状态需现场确认。'}
   else:
    self.recovery_error={'code':'TASK_RECOVERY_WRITE_UNCERTAIN','file':str(self.root/'recovery_write_pending.json'),'error_type':'PendingRecoveryWrite','message':'上次恢复记录写入未确认，已进入只读维护；保留运动所有权及原始记录，停车状态需现场确认。'}
  # A terminal result is committed across two files. A marker, persisted
  # before either write, makes crashes and ambiguous fsync failures visible on
  # restart. Do not discard it or infer a successful stop automatically.
  if not self.recovery_error:
   try:os.lstat(self.root/'terminal_write_pending.json')
   except FileNotFoundError:pass
   except OSError as exc:
    self.recovery_error={'code':'TASK_TERMINAL_WRITE_UNCERTAIN','file':str(self.root/'terminal_write_pending.json'),'error_type':type(exc).__name__,'message':'无法核对任务终态记录，已进入只读维护；保留运动所有权并现场确认停车。'}
   else:
    self.recovery_error={'code':'TASK_TERMINAL_WRITE_UNCERTAIN','file':str(self.root/'terminal_write_pending.json'),'error_type':'PendingTerminalWrite','message':'上次任务终态写入未确认，已进入只读维护；保留相关记录和运动所有权，停车状态需现场核对。'}
    try:
     marker=self.root/'terminal_write_pending.json'
     if marker.stat().st_size<=4096:
      pending=json.loads(marker.read_text());candidate=pending.get('task_id') if isinstance(pending,dict) else None
      if isinstance(candidate,str) and candidate.strip() and len(candidate)<=128:self.uncertain_terminal_task_id=candidate
    except (OSError,ValueError):pass
  try:
   with (self.root/'events.jsonl').open() as f:
    for line in deque(f,maxlen=200):
     try:
      row=json.loads(line)
      if isinstance(row,dict) and isinstance(row.get('sequence'),int) and isinstance(row.get('text'),str):self.events.append(row)
     except ValueError:continue
   if self.events:self.sequence=max(self.sequence,max(row['sequence'] for row in self.events))
  except FileNotFoundError:pass
  if not self.recovery_error and self.current and self.current['state'] not in ('finished','interrupted'):
   try:
    # Keep the lock across the recovery event and manager.json write. A
    # second Manager must not turn an active owner's task into an on-disk
    # "service restart" merely because it constructed a local instance.
    with self.motion_ownership.recovery_guard(self.current['id']):
     try:os.lstat(self.root/'terminal_write_pending.json')
     except FileNotFoundError:pass
     except OSError as exc:raise TerminalRecoveryPending('无法复核终态写入标记') from exc
     else:raise TerminalRecoveryPending('发现未确认终态写入标记')
     try:os.lstat(self.root/'recovery_write_pending.json')
     except FileNotFoundError:pass
     except OSError as exc:raise RecoveryWritePending('无法复核恢复写入标记') from exc
     else:raise RecoveryWritePending('发现未确认恢复写入标记')
     try:latest=(self.root/'manager.json').read_bytes()
     except OSError as exc:raise OwnershipConflict('无法复核恢复前状态') from exc
     if latest!=recovery_snapshot:raise OwnershipConflict('恢复前任务状态已变化，不能覆盖新记录')
     recovery_marker=self.root/'recovery_write_pending.json'
     write_json(recovery_marker,{'schema_version':1,'task_id':self.current['id'],'created_unix_s':time.time()})
     self.current.update(state='interrupted',interrupted_unix_s=time.time(),interruption_reason='service_restart',message='调度服务重启；任务未自动恢复，停车状态待核对')
     self._event('service_interrupted',self.current['message'])
     recovery_marker.unlink()
     directory_fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
     try:os.fsync(directory_fd)
     finally:os.close(directory_fd)
   except TerminalRecoveryPending as exc:
    self.uncertain_terminal_task_id=self.current.get('id')
    self.current.update(state='interrupted',interruption_reason='terminal_record_unverified',result=None,outcome=None,message='任务终态写入未确认；保留原始记录，停车状态待现场核对')
    self.recovery_error={'code':'TASK_TERMINAL_WRITE_UNCERTAIN','file':str(self.root/'terminal_write_pending.json'),'error_type':type(exc).__name__,'message':'无法确认任务终态写入，已进入只读维护；保留运动所有权及原始记录，停车状态需现场核对。'}
   except OwnershipConflict as exc:
    self.current.update(state='interrupted',interruption_reason='owner_unverified',result=None,outcome=None,message='无法核对另一管理器及任务状态；未改写原始记录，停车状态待现场核对')
    self.recovery_error={'code':'TASK_OWNER_UNVERIFIED','file':str(self.motion_ownership.lock_path),'error_type':type(exc).__name__,'message':'无法核对运动所有权；已进入只读维护并保留原记录，不能判定停车。'}
   except Exception as exc:
    # A failed append, atomic replace, or directory sync may have partially
    # committed recovery. Keep the durable marker and owner; never retry or
    # infer physical stop from a later restart.
    self.current.update(state='interrupted',interruption_reason='recovery_record_unverified',result=None,outcome=None,message='任务恢复记录写入未确认；保留原始记录，停车状态待现场核对')
    self.recovery_error={'code':'TASK_RECOVERY_WRITE_UNCERTAIN','file':str(self.root/'recovery_write_pending.json'),'error_type':type(exc).__name__,'message':'任务恢复记录写入未确认，已进入只读维护；保留运动所有权及原始记录，停车状态需现场确认。'}
 def _save(self):
  verifier=getattr(self,'writer_verifier',None)
  if verifier is not None:verifier()
  if self.recovery_error:raise Conflict(self.recovery_error['message'])
  write_json(self.root/'manager.json',{'current':self.current,'requests':self.requests,'request_payloads':self.request_payloads,'request_owners':self.request_owners,'revoked_requests':sorted(self.revoked_requests),'sequence':self.sequence})
 def _event(self,code,message):
  verifier=getattr(self,'writer_verifier',None)
  if verifier is not None:verifier()
  self.sequence+=1
  now=time.time();task_id=(self.current or {}).get('id');phase=(self.current or {}).get('state')
  row={'schema_version':1,'sequence':self.sequence,'task_id':task_id,'code':code,'text':message,'unix_s':now}
  error_codes=('stop_unverified','handoff_unconfirmed','safety_stop','failed','base_fault','cancel_delivery_failed','launch_failed','save_failed','return_failed','cancel_failed','localization_failed','navigation_failed','camera_unavailable','capture_failed')
  warning_codes=('status_stale','partial','interrupted','service_interrupted','not_found','incomplete','return_pose_unverified','capture_unconfirmed_returned')
  event={'schema_version':1,'service_instance_id':(self.service_instance or {}).get('instance_id'),'task_id':task_id,'sequence':self.sequence,'event_code':code,'phase':phase,'source':'task_manager','source_stamp':now,'severity':'error' if code in error_codes else 'warning' if code in warning_codes else 'info','result_reference':('task:'+task_id) if task_id and (self.current or {}).get('result') is not None else None}
  row['event_contract']=validate_task_event(event)
  row['announcement']={'id':str(self.sequence),'text':message,'priority':'urgent' if event['severity']=='error' else 'normal','expires_unix_s':time.time()+90,'audio_played':False,'task_id':row['task_id'],'task_state':(self.current or {}).get('state'),'source':'task_event','cancel_is_stop_proof':False}
  self.events.append(row);self.events=self.events[-200:]
  append_json(self.root/'events.jsonl',row)
  self._save()
 def ensure_accepting(self):
  verifier=getattr(self,'writer_verifier',None)
  if verifier is not None:verifier()
  with self.preparation_guard:
   if self.closing:raise Conflict('服务正在关闭，请等待退出后重新启动；不会接受新任务或切换设备')
   if self.execution_guard_error:raise Conflict('独立授权撤销未确认，拒绝新任务；保留停止和归属证据')
 def _signal_preparation_locked(self):
  # Guard serializes the registered process, so scoped cancellation never
  # signals a process belonging to a later preparation. No stop is inferred.
  if self.execution_guard is not None:
   try:self.execution_guard.cancel_preparation(self.preparation_request_id)
   except Exception:self.execution_guard_error='AUTHORITY_REVOKE_UNCONFIRMED'
  if self.preparation_process is None or self.preparation_signal is True:return
  try:self.preparation_process.send_signal(signal.SIGINT);self.preparation_signal=True
  except ProcessLookupError:self.preparation_signal=True
  except OSError:self.preparation_signal=False
 def cancel_preparation(self,request_id=None,owner_nonce=None):
  # This lock is independent of self.lock: preflight may currently hold it.
  digest=_owner_digest(owner_nonce) if owner_nonce is not None else None
  with self.preparation_guard:
   matches=(self.preparation_cancel is not None and (request_id is None or request_id==self.preparation_request_id))
   allowed=(matches and (digest is None or (request_id is not None and self.preparation_owner_digest is not None and hmac.compare_digest(digest,self.preparation_owner_digest))))
   if allowed:
    self.preparation_cancel.set()
    if self.preparation_gate is not None:self.preparation_gate.cancel()
    self._signal_preparation_locked()
   # Retain a bound handoff after preparation returns.  A caller whose
   # submission reply races cancellation must still be able to signal the
   # *same* process without acquiring the (possibly blocked) manager lock.
   # This path requires both request identity and its secret owner capability;
   # the unscoped operator preparation-cancel never targets an active task.
   active=self.active_bound_submission
   if active is None or digest is None or active['owner_digest'] is None or request_id!=active['request_id'] or not hmac.compare_digest(digest,active['owner_digest']):return bool(allowed)
   self._revoke_execution_guard(active['task_id'])
   active['cancelled']=True
   if active['signal'] is not True:
    previous=active['signal']
    try:active['process'].send_signal(signal.SIGINT);active['signal']=True
    except ProcessLookupError:active['signal']=True
    except OSError:active['signal']=False
    if active['signal'] is not previous:active['reported']=False
   return True
 def signal_unbound_preparation(self,request_id):
  key=_validate_request_id(request_id)
  with self.preparation_guard:
   if self.preparation_request_id==key and self.preparation_owner_digest is None and self.preparation_cancel is not None:
    self.preparation_cancel.set()
    if self.preparation_gate is not None:self.preparation_gate.cancel()
    self._signal_preparation_locked()

 def revoke_unaccepted_request(self,request_id):
  """Durably reject one unaccepted ID. A response is not evidence of stop.

  First signal a matching unbound preparation without waiting for the manager
  lock; then persist under that lock. A start registered while the write is in
  progress checks the tombstone under the manager lock before launch.
  """
  key=_validate_request_id(request_id)
  self.signal_unbound_preparation(key)
  with self.lock:
   self.ensure_accepting()
   if self.recovery_error:raise Conflict(self.recovery_error['message'])
   if key in self.requests:
    if key in self.request_owners:raise Conflict('该请求属于独立归属提交，不能以网页凭证撤销')
    return {'request_id':key,'revoked':False,'accepted':True,'task_id':self.requests[key],'stopped_verified':None}
   # Do not hold the manager lock over a potentially stalled storage write
   # while another live executor needs the ordinary cancellation path.
   if self.process is not None:raise PreparationPending('已有任务正在运行，暂不写撤销记录；该请求状态尚未确认')
   with self.preparation_guard:
    if self.preparation_request_id==key and self.preparation_owner_digest is not None:raise Conflict('该请求属于独立归属提交，不能以网页凭证撤销')
    if key in self.revoked_requests:return {'request_id':key,'revoked':True,'accepted':False,'task_id':None,'stopped_verified':None}
    ownership=self.motion_ownership.inspect()
    reservation=self.preparation_reservation
    # A token alone cannot explain an orphan, unreadable/missing record or
    # another task's lease. During preflight all four in-memory and durable
    # identities must still describe the same never-launched reservation.
    if reservation is not None:
     valid=(isinstance(reservation,tuple) and len(reservation)==2
            and self.preparation_cancel is not None and reservation[0] is self.preparation_cancel
            and self.motion_ownership.handle is not None
            and getattr(self.motion_ownership.handle,'closed',None) is False
            and self.motion_ownership.task_id==reservation[1]
            and ownership.get('state')=='reserved'
            and isinstance(ownership.get('record'),dict)
            and ownership['record'].get('task_id')==reservation[1]
            and ownership['record'].get('phase')=='preparing'
            and ownership['record'].get('process_group') is None)
     if not valid:raise PreparationPending('运动所有权与准备记录不一致，无法确认该请求是否曾启动；勿解除未决状态')
    elif ownership.get('state')!='free' or self.motion_ownership.handle is not None:
     raise PreparationPending('存在未核对的运动所有权，无法确认该请求是否曾启动；勿解除未决状态')
    if len(self.revoked_requests)>=MAX_REVOKED_REQUESTS:raise Conflict('撤销记录已满，需人工维护；未解除请求的不确定状态')
    if self.preparation_request_id==key and self.preparation_cancel is not None:
     self.preparation_cancel.set()
     if self.preparation_gate is not None:self.preparation_gate.cancel()
     self._signal_preparation_locked()
   self.revoked_requests.add(key)
   try:self._save()
   except Exception:
    # replace/fsync failures can leave either old or new state on disk.
    # Never treat the operation as successful or accept further work in this
    # process until the state has been inspected and reloaded.
    self.recovery_error={'code':'TASK_STATE_WRITE_UNCERTAIN','file':str(self.root/'manager.json'),'error_type':'WriteFailure','message':'撤销记录写入结果不确定，已进入只读维护；请检查存储，勿重复提交，停车状态需现场确认。'}
    raise
   return {'request_id':key,'revoked':True,'accepted':False,'task_id':None,'stopped_verified':None}
 def _finish_preparation_binding_locked(self,token):
  # Called with both locks held, in manager -> preparation order.  Handoff and
  # removal of the preparation binding are one guarded operation.  Retain an
  # exact process object, never a reusable pid, until poll observes its exit.
  if self.preparation_cancel is not token:return
  if self.preparation_process is not None and self.preparation_process is self.process:
   self.active_bound_submission={'task_id':self.current['id'],'request_id':self.preparation_request_id,'owner_digest':self.preparation_owner_digest,
      'process':self.preparation_process,'cancelled':token.is_set(),'signal':self.preparation_signal,'reported':token.is_set()}
  if self.preparation_gate is not None:self.preparation_gate.close()
  self.preparation_gate=None;self.preparation_cancel=None;self.preparation_request_id=None;self.preparation_owner_digest=None;self.preparation_process=None;self.preparation_signal=None
 def signal_task_cancel(self,task_id,owner_nonce=None):
  """Best-effort exact-process signal before acquiring the state I/O lock.

  None means no matching active registration (not rejection or stop evidence).
  True is a signal request only. False is failed delivery, retained for poll.
  Shared operator access may cancel; nonce-scoped access must match its digest.
  """
  digest=_owner_digest(owner_nonce) if owner_nonce is not None else None
  with self.preparation_guard:
   active=self.active_bound_submission
   if active is None or active.get('task_id')!=task_id:return None
   bound=active['owner_digest']
   if digest is not None and (bound is None or not hmac.compare_digest(digest,bound)):return None
   self._revoke_execution_guard(task_id)
   if not active['cancelled']:active.update(cancelled=True,reported=False)
   if active['signal'] is True:return True
   try:active['process'].send_signal(signal.SIGINT);active['signal']=True
   except ProcessLookupError:active['signal']=True
   except OSError:active['signal']=False
   active['reported']=False
   return active['signal']
 def _revoke_execution_guard(self,task_id):
  if self.execution_guard is not None:
   try:self.execution_guard.revoke(task_id)
   except Exception:self.execution_guard_error='AUTHORITY_REVOKE_UNCONFIRMED'
 def _commit_execution_guard_release(self,task_id):
  if self.execution_guard is None:return True
  try:confirmed=self.execution_guard.commit_release(task_id) is True
  except Exception:confirmed=False
  if not confirmed:self.execution_guard_error='AUTHORITY_HANDOFF_UNCONFIRMED'
  return confirmed
 def _observe_bound_cancel(self):
  # Invoked under manager lock; cancellation already signalled under the
  # independent guard.  Evidence is a signal request only, never stop proof.
  with self.preparation_guard:
   active=self.active_bound_submission
   if active is None or active['process'] is not self.process or active.get('task_id')!=(self.current or {}).get('id') or not active['cancelled'] or active['reported']:return
   active['reported']=True;delivered=active['signal'] is True
  self.current.update(state='cancelling',cancel_requested=delivered,cancel_requested_unix_s=time.time(),message='已请求取消，等待安全停车确认' if delivered else '取消信号未送达，停车尚未确认，请现场急停')
  try:self._event('cancel_requested' if delivered else 'cancel_delivery_failed',self.current['message'])
  except Exception:
   with self.preparation_guard:
    if self.active_bound_submission is active:active['reported']=False
   raise
 def start(self,payload):
  token=threading.Event()
  owner_digest=_owner_digest(payload['owner_nonce']) if isinstance(payload,dict) and 'owner_nonce' in payload else None
  with self.preparation_guard:
   if self.closing:raise Conflict('服务正在关闭，请等待退出后重新启动；不会接受新任务或切换设备')
   if self.preparation_cancel is not None:raise Conflict('已有任务正在准备，请等待结果')
   self.preparation_cancel=token;self.preparation_request_id=payload.get('request_id') if isinstance(payload,dict) else None;self.preparation_owner_digest=owner_digest;self.preparation_process=None;self.preparation_signal=None;self.preparation_gate=None
  try:return self._start(payload,token,owner_digest)
  finally:
   try:
    with self.lock:
     reservation=self.preparation_reservation
     if reservation and reservation[0] is token:
      if self.process is None and self.motion_ownership.handle is not None and (self.motion_ownership.inspect().get('record') or {}).get('phase')=='preparing':
       self.motion_ownership.release(never_launched=True)
      self.preparation_reservation=None;self.preparation_info=None
     # Keep the bound cancellation path registered across all potentially
     # blocking persistence. Clear it immediately before releasing self.lock.
     cancellation_recorded=None
     while True:
      with self.preparation_guard:
       cancelled=self.preparation_cancel is token and token.is_set() and self.preparation_process is not None
       if cancelled:
        self._signal_preparation_locked();signal_sent=self.preparation_signal
       if cancelled and signal_sent is not cancellation_recorded:
        cancellation_recorded=signal_sent
       else:
        self._finish_preparation_binding_locked(token)
        break
      if self.current and self.process is not None:
       self.current.update(state='cancelling',cancel_requested=signal_sent is True,cancel_requested_unix_s=time.time(),message='启动期间取消或期限已到，已请求停车；停车尚未确认' if signal_sent is True else '启动期间取消信号未送达，停车尚未确认，请现场急停')
       self._event('cancel_requested' if signal_sent is True else 'cancel_delivery_failed',self.current['message'])
   finally:
    # Even if persistence raises, maintain the bound process cancellation path.
    with self.lock:
     with self.preparation_guard:self._finish_preparation_binding_locked(token)
 def _start(self,payload,preparation_token,owner_digest):
  with self.lock:
   self.ensure_accepting()
   if self.recovery_error:raise Conflict(self.recovery_error['message'])
   validate_legacy_task_request(payload)
   if payload.get('task') not in ('find_bottle','find_object','map_room','resume_search','return_home') or payload.get('allow_motion') is not True:raise ValueError('仅支持find_bottle/map_room，需明确allow_motion=true')
   task=payload['task'];target=payload.get('target','bottle')
   if task!='map_room' and os.environ.get('ROSDEMO_SEARCH_SKILLS_ADAPTER','delegate') not in ('delegate','legacy'):
    raise ValueError('ROSDEMO_SEARCH_SKILLS_ADAPTER必须为delegate或legacy；未启动任务')
   if task=='find_bottle' and target!='bottle':raise ValueError('find_bottle只支持bottle，其他目标使用find_object')
   if task!='map_room':target_name(target)
   options=payload.get('mapping',{})
   if not isinstance(options,dict):raise ValueError('mapping须为对象')
   mode=options.get('mode','room')
   if mode not in ('room','rectangle'):raise ValueError('建图模式无效')
   if task=='map_room' and payload.get('new_map_confirmed') is not True:raise ValueError('新建地图须明确确认，不会删除历史地图')
   sizes=[options.get('forward',6),options.get('left',1),options.get('right',9)]
   if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not 0<=x<=20 for x in sizes) or sizes[0]<=0 or sizes[2]<=0:raise ValueError('范围参数无效')
   key=_validate_request_id(payload.get('request_id'))
   if key in self.revoked_requests:raise Conflict('该请求编号已永久撤销，未启动执行器；请使用新编号')
   signature=json.dumps({'task':task,'target':target,'mapping':options,'parent_task_id':payload.get('parent_task_id')},sort_keys=True)
   if key in self.requests:
    bound=self.request_owners.get(key)
    if (bound is None)!=(owner_digest is None) or (bound is not None and not hmac.compare_digest(bound,owner_digest)):raise Conflict('请求归属无法确认，未接管已有任务')
    if key in self.request_payloads and self.request_payloads[key]!=signature:raise Conflict('同一请求ID不能更换任务或目标，请重新提交')
    return {'id':self.requests[key],'duplicate':True}
   if owner_digest is not None and payload['start_deadline_monotonic_s']-time.monotonic()>60.0:raise ValueError('归属绑定提交的启动期限不能超过60秒')
   if payload.get('start_deadline_monotonic_s') is not None and time.monotonic()>=payload['start_deadline_monotonic_s']:raise Conflict('任务启动期限已过，未启动执行器')
   self.poll()
   if self.process is not None or stop_ack_required(self.current):raise Conflict('仍有任务或上次任务未核对；不能重复启动')
   recovery=None
   if task in ('resume_search','return_home'):
    if not self.current or payload.get('parent_task_id')!=self.current['id'] or payload.get('recovery_confirmed') is not True:raise ValueError('恢复需匹配上次任务并确认当前定位与现场条件')
    result=dict(self.current.get('result') or {})
    if not result.get('map_sha256'):
     try:
      plan=json.loads((Path(self.current['directory'])/'fresh_plan.json').read_text())
      result.update(map_prefix=plan['map_prefix'],map_sha256=plan['map_sha256'])
     except (OSError,ValueError,KeyError):pass
    if self.current['task']=='map_room' or result.get('stopped_verified') is not True or result.get('returned') is not False or not result.get('map_sha256') or not result.get('home'):raise Conflict('上次结果没有可用恢复记录，请从门口发起新任务')
    target=result.get('target','bottle');target_name(target)
    recovery_dir=self.root/'recovery';recovery_dir.mkdir(exist_ok=True)
    recovery=str(recovery_dir/(self.current['id']+'.json'))
    write_json(Path(recovery),result)
   task_id=uuid.uuid4().hex
   try:self.motion_ownership.acquire(task_id,task)
   except OwnershipConflict as exc:raise Conflict(str(exc)) from exc
   self.preparation_reservation=(preparation_token,task_id)
   previous_id=(self.current or {}).get('id')
   self.preparation_info={'request_id':key,'task_id':task_id,'task':task,'phase':'preflight','started_unix_s':time.time()}
  # The lease prevents cooperating starts and mode/map changes during the slow
  # probe. The manager lock must remain available for status and cancellation.
  check=self.preflight(task) if self.preflight else None
  with self.lock:
   self.ensure_accepting()
   # Revocation can be persisted while the preflight runs outside this lock.
   # Recheck durable state independently of the cancellation-token handoff.
   if key in self.revoked_requests:raise Conflict('该请求编号已永久撤销，未启动执行器；请使用新编号')
   if preparation_token.is_set():raise Conflict('任务准备已取消，未启动执行器')
   reservation=self.preparation_reservation
   owner=self.motion_ownership.inspect()
   if not reservation or reservation[0] is not preparation_token or reservation[1]!=task_id or self.motion_ownership.handle is None or owner['state']!='reserved' or (owner.get('record') or {}).get('task_id')!=task_id or (owner.get('record') or {}).get('phase')!='preparing':raise Conflict('准备期间运动所有权已变化，未启动执行器')
   if self.process is not None or (self.current or {}).get('id')!=previous_id or stop_ack_required(self.current):raise Conflict('准备期间任务状态已变化，未启动执行器')
   if check is not None and (not isinstance(check,dict) or not check.get('ready')):raise Conflict('；'.join(check.get('issues') or ['就绪检查未通过']) if isinstance(check,dict) else '就绪检查返回格式错误')
   localization_context=None
   if task!='map_room' and (self.require_localization_context or (isinstance(check,dict) and check.get('loaded_map') is not None)):
    try:localization_context=make_start_context(check,task_id)
    except LocalizationSessionError as exc:raise Conflict('定位会话未确认，未启动执行器：'+str(exc)) from exc
   if recovery and localization_context is not None:
    try:verify_recovery_bundle(result,prefix=localization_context['prefix'],expected_digest=localization_context['map_bundle_digest'])
    except MapBundleError as exc:raise Conflict('旧任务地图完整版本无法匹配，未启动恢复；请核对定位后新建任务：'+str(exc)) from exc
   if self.current:
    archive=self.root/'history';archive.mkdir(exist_ok=True)
    write_json(archive/(self.current['id']+'.json'),self.current)
   directory=self.photos/f'{task}_{time.strftime("%Y%m%d_%H%M%S")}_{task_id[:8]}'
   env=dict(os.environ,ROSDEMO_SEARCH_OUTPUT=str(directory),ROSDEMO_SEARCH_TARGET=target,ROSDEMO_TASK_ID=task_id)
   env.pop('ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT',None);env.pop('ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED',None)
   if localization_context is not None:
    env['ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT']=json.dumps(localization_context)
    env['ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED']='1'
   env.pop('ROSDEMO_RECOVERY_RESULT',None);env.pop('ROSDEMO_SEARCH_OPERATION',None)
   receipts=self.root/'requests';receipts.mkdir(exist_ok=True)
   write_json(receipts/(task_id+'.json'),{'id':task_id,'task':task,'target':target if task!='map_room' else None,'mapping':options,'service_instance':copy.deepcopy(self.service_instance),'localization_context':localization_context,'configuration':fingerprint(self.root if task!='map_room' else None)})
   if recovery:env.update(ROSDEMO_RECOVERY_RESULT=recovery,ROSDEMO_SEARCH_OPERATION=task)
   command=['bash',str(self.launcher),'search']
   if task=='map_room':
    adapter=Path(__file__).with_name('mapping_adapter.py')
    command=['bash',str(self.launcher),'mapping-adapter','--output',str(directory),'--mode',mode]
    if mode=='rectangle':
     for flag,value in zip(('--forward','--left','--right'),sizes):command.extend([flag,str(value)])
   task_message='建图任务已提交，正在检查就绪条件' if task=='map_room' else '找'+target_name(target)+'任务已提交，正在检查就绪条件'
   if recovery:task_message='恢复任务已提交，重新核对定位和安全门控'
   self.current={'parent_task_id':payload.get('parent_task_id') if recovery else None,'id':task_id,'target':target if task!='map_room' else None,'task':task,'state':'preparing','message':task_message,'directory':str(directory),'started_unix_s':time.time(),'cancel_requested':False,'launch_state':'intent_saved_before_spawn'}
   self.stale_status=False;self.executor_observation=None;self.last_executor_stamp=None;self.last_progress=time.monotonic();self.requests[key]=task_id;self.request_payloads[key]=signature
   if owner_digest is not None:self.request_owners[key]=owner_digest
   # Persist the request identity and conservative ownership BEFORE spawning.
   # A crash at either side of spawn must not turn the next boot into idle.
   try:self._save()
   except Exception:
    self.current.update(state='interrupted',interruption_reason='launch_intent_write_failed',interrupted_unix_s=time.time(),message='启动记录未确认持久化，未启动执行器；请检查存储后核对任务')
    raise
   gate=None;granted=False;launch_deadline=payload.get('start_deadline_monotonic_s');execution_fds=()
   gate_launcher=str(self.launcher.resolve());gate_operation='mapping-adapter' if task=='map_room' else 'search'
   gate_mapping={'output':str(directory),'mode':mode,'forward':sizes[0],'left':sizes[1],'right':sizes[2]} if task=='map_room' else None
   try:
    self.log=(self.root/f'{task_id}.log').open('wb')
    if self.execution_guard is not None:
     self.execution_guard.prepare(task_id,copy.deepcopy(payload),copy.deepcopy(check or {}))
     child_context=getattr(self.execution_guard,'child_context',None)
     if child_context is not None:
      bootstrap=child_context(task_id)
      if (not isinstance(bootstrap,dict) or set(bootstrap)!={'env','pass_fds'}
          or not isinstance(bootstrap['env'],dict) or set(bootstrap['env'])-{'ROSDEMO_EXECUTOR_HEALTH_FD'}
          or type(bootstrap['pass_fds']) is not tuple
          or any(type(fd) is not int or fd<3 for fd in bootstrap['pass_fds'])):
       raise ValueError('invalid trusted executor bootstrap')
      execution_fds=bootstrap['pass_fds']
      if (bool(bootstrap['env'])!=bool(execution_fds) or len(execution_fds)>1
          or bootstrap['env'] and bootstrap['env'].get('ROSDEMO_EXECUTOR_HEALTH_FD')!=str(execution_fds[0])):
       raise ValueError('executor descriptor and environment mismatch')
      env.update(bootstrap['env'])
     execution_launch=getattr(self.execution_guard,'executor_launch',None)
     target=execution_launch(task_id) if execution_launch is not None else None
     if target is not None:
      from framework.mapping_execution import mapping_execution_artifact
      from framework.bound_spawn_gate_candidate import _fixed_argv
      if task!='map_room' or not self.preexec_gate or len(execution_fds)!=1:
       raise ValueError('prepared mapping requires gated owned execution')
      if not isinstance(target,dict) or set(target)!={'executable','execution_artifact'}:
       raise ValueError('fixed prepared mapping launch required')
      artifact=mapping_execution_artifact(target['execution_artifact'])
      if artifact['session_directory']!=str(directory):raise ValueError('prepared mapping output directory mismatch')
      _fixed_argv(target['executable'],'mapping-task')
      gate_launcher=target['executable'];gate_operation='mapping-task';gate_mapping=None
      self.current['execution_entry']={'kind':'prepared_mapping','executable':gate_launcher,'artifact':artifact}
     elif task=='map_room' and execution_fds:
      raise ValueError('managed mapping cannot fall back to legacy full bringup')
    with self.preparation_guard:
     if preparation_token.is_set():raise Conflict('任务准备已取消，未启动执行器')
     if payload.get('start_deadline_monotonic_s') is not None and time.monotonic()>=payload['start_deadline_monotonic_s']:raise Conflict('任务启动期限已过，未启动执行器')
    self.motion_ownership.update('launching')
    with self.preparation_guard:
     if preparation_token.is_set():raise Conflict('启动记录写入期间已取消，未启动执行器；须核对所有权')
     if payload.get('start_deadline_monotonic_s') is not None and time.monotonic()>=payload['start_deadline_monotonic_s']:raise Conflict('启动记录写入期间期限已过，未启动执行器；须核对所有权')
    # Publish the gate before potentially blocking Popen. Supported production
    # submissions, including ordinary operator requests, cannot exec the task
    # until process registration and preparation persistence complete. Test
    # spawners without Popen/pass_fds semantics retain explicit legacy behavior.
    # Grant is irreversible; independent motion gates remain authoritative.
    if owner_digest is not None or self.preexec_gate:
     if launch_deadline is None:launch_deadline=time.monotonic()+30.0
     gate=self._gate_factory(gate_launcher,gate_operation,int(launch_deadline*1e9),mapping=gate_mapping)
     with self.preparation_guard:
      if preparation_token.is_set():gate.cancel();raise Conflict('任务准备已取消，未启动执行器')
      self.preparation_gate=gate
     try:
      if execution_fds:self.process=gate.spawn(env=env,stdout=self.log,spawn=self.spawn,pass_fds=execution_fds)
      else:self.process=gate.spawn(env=env,stdout=self.log,spawn=self.spawn)
     finally:
      closing,execution_fds=execution_fds,()
      for descriptor in closing:os.close(descriptor)
    else:self.process=self.spawn(command,env=env,stdin=subprocess.DEVNULL,stdout=self.log,stderr=subprocess.STDOUT,start_new_session=True)
    with self.preparation_guard:
     self.preparation_process=self.process
     deadline=launch_deadline
     if deadline is not None and time.monotonic()>=deadline:preparation_token.set()
     if preparation_token.is_set():self._signal_preparation_locked()
    register_process=getattr(self.execution_guard,'register_process',None) if self.execution_guard is not None else None
    if register_process is not None and not preparation_token.is_set():register_process(task_id,self.process)
    self.motion_ownership.update('active',getattr(self.process,'pid',None))
    self.current['launch_state']='spawn_returned'
    # A gated child is still waiting for permission. Persist a
    # preparation event first; do not announce task_started until the permit
    # was actually written. No event proves that the child executed.
    self._event('task_prepared' if gate is not None else 'task_started',self.current['message'])
    # A trusted observation adapter can still stall. Never run it while
    # holding the independent cancellation registration lock. Recheck the
    # cancellation token below before the irreversible permit write.
    if self.execution_guard is not None and not preparation_token.is_set():self.execution_guard.before_permit(task_id)
    with self.preparation_guard:
     if deadline is not None and time.monotonic()>=deadline:preparation_token.set()
     if gate is not None and not preparation_token.is_set():
      granted=gate.grant()
      if not granted:preparation_token.set()
     if preparation_token.is_set():
      if gate is not None:gate.cancel()
      self._signal_preparation_locked()
    if gate is not None and not granted:
     raise Conflict('启动许可未确认，已请求停车并保留权属；请核对停止状态')
    if granted:
     self.current['launch_state']='permit_granted'
     self._event('task_started',self.current['message'])
    # Storage and scheduling can consume the remaining deadline after grant;
    # a signal request does not establish a stop or revoke an issued permit.
    with self.preparation_guard:
     if deadline is not None and time.monotonic()>=deadline:preparation_token.set()
     if preparation_token.is_set():self._signal_preparation_locked()
   except Exception:
    self._revoke_execution_guard(task_id)
    if self.process is not None:
     # Once spawn returns, failure to persist the active owner or started
     # event must not leave a child silently running after HTTP reports an
     # error. This only requests cancellation; it never proves a stop.
     with self.preparation_guard:
      if self.preparation_gate is not None:self.preparation_gate.cancel()
      self.preparation_process=self.process
      preparation_token.set();self._signal_preparation_locked()
      signal_sent=self.preparation_signal is True
     precommit=gate is not None and not granted
     self.current.update(state='cancelling',launch_state='permit_not_granted' if precommit else 'spawn_returned_persistence_failed',cancel_requested=signal_sent,cancel_requested_unix_s=time.time(),message=('启动许可未确认' if precommit else '启动后状态记录失败')+('，已请求停车；停车尚未确认' if signal_sent else '且停止信号未送达，停车尚未确认，请现场急停'))
    else:
     if self.log:self.log.close();self.log=None
     self.current.update(state='interrupted',launch_state='spawn_failed',interruption_reason='preparation_cancelled' if preparation_token.is_set() else 'executor_launch_failed',interrupted_unix_s=time.time(),message='执行器未确认启动；保留请求记录，不自动重试，请核对现场及日志')
    # Storage can itself be the failed dependency. Preserve the original
    # exception and retain the lease/process even if diagnostic I/O fails.
    try:self._event('launch_failed',self.current['message'])
    except Exception:pass
    raise
   finally:
    # Includes cancellation after a trusted channel was duplicated but before
    # Popen. Only these Manager-owned duplicates are closed here.
    closing,execution_fds=execution_fds,()
    for descriptor in closing:
     try:os.close(descriptor)
     except OSError:self.execution_guard_error='EXECUTOR_DESCRIPTOR_CLEANUP_UNCONFIRMED'
   return {'id':task_id,'duplicate':False}
 def _cancel_without_persistence(self,task_id,digest):
  # Manager lock is held. This path only targets the exact current process;
  # a delivered signal is a request and never evidence that wheels stopped.
  if not self.current or self.current.get('id')!=task_id:raise Conflict('记录异常且任务ID不匹配，无法确认取消目标；请现场停车')
  if digest is not None:
   owners=[self.request_owners.get(key) for key,value in self.requests.items() if value==task_id]
   if not any(bound is not None and hmac.compare_digest(bound,digest) for bound in owners):raise Conflict('请求归属无法确认，未取消任务')
  if self.process is None:raise Conflict('任务记录异常，未找到当前进程；停车未确认，请现场检查')
  self._revoke_execution_guard(task_id)
  with self.preparation_guard:
   active=self.active_bound_submission
   if active is not None and active['process'] is not self.process:active=None
   try:
    if active is None or active.get('signal') is not True:self.process.send_signal(signal.SIGINT)
   except (ProcessLookupError,OSError) as exc:raise Conflict('无法确认停止信号送达，停车未确认，请现场急停') from exc
   if active is not None:active.update(cancelled=True,signal=True,reported=False)
  self.current.update(state='cancelling',cancel_requested=True,message='记录异常，已请求停止；未确认停车，请现场检查')
  return dict(self.current,stopped_verified=None,record_persisted=False)
 def cancel(self,task_id,owner_nonce=None):
  digest=_owner_digest(owner_nonce) if owner_nonce is not None else None
  early=self.signal_task_cancel(task_id,owner_nonce)
  with self.lock:
   if early is False:
    try:self._observe_bound_cancel()
    except Exception:
     self.recovery_error={'code':'TASK_STATE_WRITE_UNCERTAIN','file':str(self.root/'manager.json'),'error_type':'CancelRecordFailure','message':'取消失败记录写入未确认，已进入维护；停车状态需现场核对。'}
    raise Conflict('取消信号未送达，停车尚未确认，请现场急停并检查任务记录')
   if self.recovery_error:return self._cancel_without_persistence(task_id,digest)
   try:self.poll()
   except Exception:
    self.recovery_error={'code':'TASK_STATE_WRITE_UNCERTAIN','file':str(self.root/'manager.json'),'error_type':'PollFailure','message':'状态更新失败，已进入只读维护；停车状态需现场确认。'}
    return self._cancel_without_persistence(task_id,digest)
   if not self.current or self.current['id']!=task_id:raise Conflict('任务ID不匹配，未取消其他任务')
   if digest is not None:
    owners=[self.request_owners.get(key) for key,value in self.requests.items() if value==task_id]
    if not any(bound is not None and hmac.compare_digest(bound,digest) for bound in owners):raise Conflict('请求归属无法确认，未取消任务')
   if self.process is not None and not self.current['cancel_requested']:
    error=None
    with self.preparation_guard:
     active=self.active_bound_submission
     if active is not None and active['process'] is not self.process:active=None
     if active is None or active['signal'] is not True:
      try:self.process.send_signal(signal.SIGINT)
      except ProcessLookupError:pass
      except OSError as e:error=e
     if active is not None:
      # Scoped and operator cancellation can race. Share one delivery record
      # under the same guard, so the same child does not get two interrupts.
      active.update(cancelled=True,signal=error is None,reported=True)
    if error is not None:
     # A failed signal is still an outstanding stop request.  Preserve this
     # state until the process exits or an operator successfully retries it;
     # otherwise fresh executor progress can hide the failed cancellation.
     self.current.update(state='cancelling',cancel_requested=False,cancel_requested_unix_s=time.time(),message='取消信号未送达，停车尚未确认，请现场急停并保留日志')
     self._event('cancel_delivery_failed','取消信号未送达，停车尚未确认，请现场急停并保留日志')
     raise Conflict('取消信号未送达，不能判定已停车：'+str(error)) from error
    self.current['cancel_requested']=True;self.current.update(state='cancelling',cancel_requested_unix_s=time.time(),message='已请求取消，等待安全停车确认')
    self._event('cancel_requested',self.current['message'])
   return self.current.copy()
 def request_status(self,key):
  _validate_request_id(key)
  with self.lock:
   if self.recovery_error:raise PreparationPending('任务记录不可读，无法确认请求是否已接收；请先完成维护核对')
   task_id=self.requests.get(key)
   if key in self.revoked_requests:return {'request_id':key,'accepted':False,'revoked':True,'task_id':None,'current_task':False,'motion_submitted':False,'stopped_verified':None}
   if task_id is None:
    with self.preparation_guard:
     if self.preparation_cancel is not None and self.preparation_request_id==key:raise PreparationPending('该请求仍在准备，结果尚未确定；请按原编号稍后查询')
     preparing=self.preparation_cancel is not None
    # After a crash an orphaned lease can outlive its in-memory request ID.
    # Do not claim that an unrecorded request was rejected until recovery.
    if not preparing and self.process is None and self.motion_ownership.inspect()['state']!='free':raise PreparationPending('存在未核对的运动所有权，不能判定该请求是否曾启动')
   return {'request_id':key,'accepted':task_id is not None,'revoked':False,'task_id':task_id,'current_task':bool(task_id and self.current and self.current['id']==task_id),'motion_submitted':False}
 def owned_request_status(self,key,owner_nonce):
  digest=_owner_digest(owner_nonce)
  with self.lock:
   status=self.request_status(key)
   task_id=status['task_id']
   if task_id is None:return dict(status,owned_by_caller=False)
   bound=self.request_owners.get(key)
   if bound is None or not hmac.compare_digest(bound,digest):
    return {'request_id':key,'accepted':None,'task_id':None,'owned_by_caller':False,'motion_submitted':False}
   return dict(status,owned_by_caller=True)
 def acknowledge_stop(self,task_id,confirmed,handoff_inspected=False):
  with self.lock:
   if self.recovery_error:raise Conflict(self.recovery_error['message'])
   if confirmed is not True or not self.current or self.current['id']!=task_id:raise ValueError('需匹配任务ID并明确现场停车确认')
   self.poll()
   if self.process is not None:raise Conflict('进程仍在运行，先取消任务')
   if self.current.get('operator_stop_ack'):return self.current.copy()
   cleanup_errors=(self.current.get('result') or {}).get('cleanup_errors',[])
   if (not isinstance(cleanup_errors,list) or cleanup_errors) and handoff_inspected is not True:
    raise Conflict('清理未确认；请检查导航目标、暂停状态及现场停车后再确认')
   lockpath=self._task_legacy_lockpath()
   lockpath.parent.mkdir(parents=True,exist_ok=True)
   with lockpath.open('a') as f:
    try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise Conflict('仍有搜索进程持有锁，请先停止它')
    owner=self.motion_ownership.inspect()
    if owner['state']=='unreadable':raise Conflict('运动所有权记录不可读，需先维护')
    if owner['state']=='reserved':
     try:
      self.motion_ownership.adopt_for_ack(task_id)
      record=self.motion_ownership.inspect()['record'];group=record.get('process_group')
      if record.get('phase')!='preparing' and (not isinstance(group,int) or not self._group_gone(group)):raise Conflict('执行进程组未确认退出；保留运动所有权')
      if not self._legacy_motion_locks_free(skip=lockpath):raise Conflict('其他运动入口仍持锁；保留运动所有权')
      if self.execution_guard is not None and not self.execution_guard.finish(task_id,self.current.get('result') or {},group_gone=True,legacy_locks_free=True):raise Conflict('独立授权交接未确认；人工停车确认不能替代，保留运动所有权')
      self.motion_ownership.release(never_launched=record.get('phase')=='preparing',confirmed_stopped=True,group_gone=True)
      if not self._commit_execution_guard_release(task_id):raise Conflict('旧记录已释放但独立授权交接未确认；保持维护，禁止新任务')
     except OwnershipConflict as exc:raise Conflict(str(exc)) from exc
    self.current.update(state='finished',operator_stop_ack=True,operator_stop_ack_unix_s=time.time(),message='现场已确认停车；未将上轮任务改记为成功')
    self._event('operator_stop_ack',self.current['message'])
   return self.current.copy()
 def _task_legacy_lockpath(self):
  return Path.home()/'rosdemo_room_sessions/launch.lock' if self.current.get('task')=='map_room' else Path('/tmp')/f'rosdemo-object-search-{os.getuid()}.lock'
 def poll(self):
  with self.lock:
   if self.recovery_error:return
   if self.process is None:
    self._release_owner_if_safe();return
   self._observe_bound_cancel()
   directory=Path(self.current['directory']);code=self.process.poll()
   if code is None:
    try:status=json.loads((directory/'status.json').read_text())
    except (OSError,ValueError):status=None
    observation=inspect_status(status,self.current['id'],last_accepted_stamp=self.last_executor_stamp);valid=observation['valid']
    self.executor_observation=observation
    # Recognition is only transient progress, never final target proof. Drop it
    # as soon as the enclosing status is stale, malformed or belongs elsewhere.
    self.current.pop('recognition_progress',None)
    stale=not valid and time.time()-self.current['started_unix_s']>15
    if stale and not getattr(self,'stale_status',False):
     self.stale_status=True
     self._event('status_stale','任务状态暂未更新，不能确认当前进度或停车；请查看现场与日志')
    if valid:
     self.last_executor_stamp=status['updated_unix_s']
     recognition=status.get('recognition') if observation['identity']=='matched' and -2<=observation['age_s']<=2.5 else None
     if isinstance(recognition,dict):
      count=recognition.get('candidate_frames');reason=recognition.get('reason')
      if type(count) is int and 0<=count<=2 and (reason is None or isinstance(reason,str) and len(reason)<=120 and reason.isprintable()):
       self.current['recognition_progress']={'candidate_frames':count,'reason':reason,'task_id':self.current['id'],'observed_unix_s':status['updated_unix_s']}
     live=accept_task_live(status.get('live_telemetry'),self.current['id'],status['updated_unix_s']) if observation['identity']=='matched' else None
     if live is not None:self.current['task_live_telemetry']=live
     else:self.current.pop('task_live_telemetry',None)
     if isinstance(status.get('motor_bus'),dict):self.current['motor_bus_observation']=status['motor_bus']
     if getattr(self,'stale_status',False):
      self.stale_status=False;self._event('status_recovered','任务状态更新已恢复')
     if self.current['state']!='cancelling' and not self.current['cancel_requested'] and status['state']!='finished' and (status['state'],status['message'])!=(self.current['state'],self.current['message']):
      self.current.update(state=status['state'],message=status['message']);self._event(status['state'],status['message'])
    if time.monotonic()-getattr(self,'last_progress',time.monotonic())>=POLICY['feedback']['progress_interval_s']:
     self.last_progress=time.monotonic()
     text=self.current['message'] if valid else '任务状态暂未更新，请查看页面；不代表任务已完成'
     self._event('progress',text)
    return
   self.current.pop('recognition_progress',None)
   try:
    result=validate_terminal(json.loads((directory/'result.json').read_text()),self.current['id'])
    result['result_identity']='matched' if result.get('task_id')==self.current['id'] else 'legacy_unbound'
   except (OSError,ValueError) as e:result={'error':f'进程退出码{code}，最终结果不可用：{e}。查看原始任务文件；不能推定已停车。','stopped_verified':False,'returned':False,'photo':None}
   if code!=0 and not result.get('error'):result=dict(result,error=f'任务进程异常退出：{code}，不能判为成功')
   self.stale_status=False
   if self.current['task']=='map_room':result['error']=mapping_error(result.get('mapping_result') or {},result.get('error'))
   result=normalize_result(result,self.current['task'])
   outcome=mapping_outcome(result) if self.current['task']=='map_room' else describe(result)
   result.setdefault('failure',classify(result.get('error'),result.get('phase'),result.get('stopped_verified',False)))
   marker=self.root/'terminal_write_pending.json'
   try:
    write_json(marker,{'schema_version':1,'task_id':self.current['id'],'created_unix_s':time.time()})
    self.current.update(state='finished',finished_unix_s=time.time(),message=outcome['message'],outcome=outcome,result=result,exit_code=code)
    with self.preparation_guard:
     if self.active_bound_submission is not None and self.active_bound_submission['process'] is self.process:self.active_bound_submission=None
    self.process=None
    if self.log:self.log.close();self.log=None
    self._event(outcome['code'],outcome['message'])
    marker.unlink()
    directory_fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(directory_fd)
    finally:os.close(directory_fd)
   except Exception as exc:
    self.recovery_error={'code':'TASK_TERMINAL_WRITE_UNCERTAIN','file':str(marker),'error_type':type(exc).__name__,'message':'任务终态写入未确认，已进入只读维护；保留运动所有权及日志，停车状态需现场核对。'}
    self.uncertain_terminal_task_id=self.current.get('id') if self.current else None
    raise
   self._release_owner_if_safe()
 def _group_gone(self,group):
  try:os.killpg(group,0);return False
  except ProcessLookupError:return True
  except (PermissionError,OSError):return False
 def _legacy_motion_locks_free(self,skip=None):
  # Mapping launches a separate process group; parent exit alone is insufficient.
  paths=(Path('/tmp')/f'rosdemo-object-search-{os.getuid()}.lock',Path.home()/'rosdemo_room_sessions/launch.lock')
  for path in paths:
   if path==skip:continue
   try:
    with path.open('r') as f:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except FileNotFoundError:continue
   except (BlockingIOError,OSError):return False
  return True
 def _release_owner_if_safe(self):
  if self.recovery_error or self.motion_ownership.handle is None or self.process is not None:return
  result=(self.current or {}).get('result') or {};record=self.motion_ownership.inspect().get('record') or {};group=record.get('process_group')
  # A fresh zero wheel sample does not resolve failed goal cancellation or
  # supervisor/child cleanup. Preserve ownership for explicit inspection.
  cleanup_errors=result.get('cleanup_errors',[])
  if not isinstance(cleanup_errors,list) or cleanup_errors:return
  if result.get('stopped_verified') is True and isinstance(group,int) and self._group_gone(group) and self._legacy_motion_locks_free():
   if self.execution_guard is not None and not self.execution_guard.finish(self.current['id'],result,group_gone=True,legacy_locks_free=True):return
   self.motion_ownership.release(confirmed_stopped=True,group_gone=True)
   self._commit_execution_guard_release(self.current['id'])
 def status(self):
  with self.lock:
   self.poll()
   recoverable=False
   result=self.current.get('result') if self.current else None
   if not self.recovery_error and isinstance(result,dict) and result.get('stopped_verified') is True and result.get('returned') is False and self.current['task']!='map_room':
    recoverable=bool(result.get('home') and (result.get('map_sha256') or (Path(self.current['directory'])/'fresh_plan.json').is_file()))
   current=copy.deepcopy(self.current)
   if current:
    if self.recovery_error and self.recovery_error.get('code') in ('TASK_TERMINAL_WRITE_UNCERTAIN','TASK_RECOVERY_WRITE_UNCERTAIN'):
     # In-memory and even on-disk results can be a half-committed terminal
     # write. Keep originals on disk but do not report them as verified facts.
     is_terminal=self.recovery_error['code']=='TASK_TERMINAL_WRITE_UNCERTAIN'
     current.update(state='interrupted',result=None,outcome=None,message='任务终态写入未确认；请现场核对停车并检查原始记录' if is_terminal else '任务恢复记录写入未确认；请现场核对停车并检查原始记录',terminal_record_unconfirmed=is_terminal,recovery_record_unconfirmed=not is_terminal)
    current['lifecycle_contract']=project_task(current)
    if self.process is not None:current['power']=assess_power(current.get('motor_bus_observation'))
    current['summary']=task_summary(current)
    current['executor_observation']=copy.deepcopy(getattr(self,'executor_observation',None)) if self.process is not None else None
   preparation=copy.deepcopy(self.preparation_info)
   if preparation:
    with self.preparation_guard:preparation['cancel_requested']=self.preparation_cancel is not None and self.preparation_cancel.is_set()
   value={'recoverable':recoverable,'schema_version':1,'current':current,'preparation':preparation,'last_sequence':self.sequence,'capabilities':['find_bottle','find_object','map_room','cancel','resume_search','return_home'],'motion_ownership':self.motion_ownership.inspect(),'auto_resume':False,'status_stale':getattr(self,'stale_status',False),'maintenance_required':self.recovery_error is not None,'recovery_error':copy.deepcopy(self.recovery_error)}
   if self.execution_guard is not None:
    try:value['execution_authority']=self.execution_guard.snapshot()
    except Exception:value['execution_authority']={'state':'UNKNOWN','stopped_verified':None}
    value['execution_authority_error']=self.execution_guard_error
    value['maintenance_required']=value['maintenance_required'] or self.execution_guard_error is not None
   return value
 def history(self):
  with self.lock:
   rows=[]
   for p in sorted((self.root/'history').glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:20]:
    try:
     row=json.loads(p.read_text());row['summary']=task_summary(row);rows.append(row)
    except (ValueError,OSError,TypeError,AttributeError,KeyError):continue
   return rows
 def event_list(self,after):
  with self.lock:
   return self.project_event_rows([event for event in self.events if event['sequence']>after])
 def project_event_rows(self,events):
  # This projection also applies to announcements cached before maintenance.
  # Raw events remain unchanged in memory and on disk for diagnostics.
  with self.lock:
   uncertainty=(self.recovery_error or {}).get('code')
   uncertain=uncertainty in ('TASK_TERMINAL_WRITE_UNCERTAIN','TASK_RECOVERY_WRITE_UNCERTAIN')
   rows=[]
   for event in events:
    row=copy.deepcopy(event)
    announcement=row.get('announcement') if isinstance(row.get('announcement'),dict) else {}
    contract=row.get('event_contract') if isinstance(row.get('event_contract'),dict) else {}
    terminal=announcement.get('task_state') in ('finished','interrupted') or contract.get('phase') in ('finished','interrupted')
    relevant=self.uncertain_terminal_task_id is None or row.get('task_id')==self.uncertain_terminal_task_id
    if uncertain and terminal and relevant:
     recovery=uncertainty=='TASK_RECOVERY_WRITE_UNCERTAIN'
     code='recovery_unconfirmed' if recovery else 'terminal_unconfirmed'
     text='任务恢复记录写入未确认，请现场核对停车并检查原始记录' if recovery else '任务终态写入未确认，请现场核对停车并检查原始记录'
     row.update(code=code,text=text,terminal_record_unconfirmed=not recovery,recovery_record_unconfirmed=recovery)
     if contract:contract.update(event_code=code,phase='interrupted',severity='error')
     if announcement:announcement.update(text=text,task_state='interrupted',priority='urgent')
    rows.append(row)
   return rows
 def photo(self):
  with self.lock:
   result=(self.current or {}).get('result') or {};saved=(result.get('photo') or {}).get('saved')
   if not saved:raise FileNotFoundError('本轮尚无照片')
   # Visual-evidence captures use JPEG; historical capture directories use PNG.
   name='detected.jpg' if (result.get('photo') or {}).get('capture_mode')=='visual_evidence' else 'detected.png'
   p=(Path(saved)/name).resolve()
   if not p.is_relative_to(self.photos):raise ValueError('照片路径不在结果目录内')
   return p
 def shutdown(self):
  # Publish shutdown before waiting on cancellation or manager.lock.  Start
  # registers its preparation token under the same guard: requests that
  # registered first are cancelled below; requests arriving later are denied.
  # Do not hold this guard while acquiring manager.lock (opposite lock order).
  with self.preparation_guard:
   self.closing=True
   active_task_id=(self.active_bound_submission or {}).get('task_id')
   if self.preparation_cancel is not None:
    self.preparation_cancel.set()
    if self.preparation_gate is not None:self.preparation_gate.cancel()
    self._signal_preparation_locked()
  self.cancel_preparation()
  if active_task_id is not None:self.signal_task_cancel(active_task_id)
  with self.lock:
   if self.process:self.cancel(self.current['id'])
  end=time.monotonic()+8
  while self.process and time.monotonic()<end:self.poll();time.sleep(.1)
  if self.process:
   with self.lock:
    self.current.update(state='interrupted',interrupted_unix_s=time.time(),interruption_reason='shutdown_timeout',message='服务退出时尚未确认任务结束，请现场核对停车')
    self._event('stop_unverified',self.current['message'])
