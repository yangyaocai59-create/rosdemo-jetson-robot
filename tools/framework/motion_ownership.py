"""Persistent admission for cooperating task managers; never publishes velocity.

The file lock prevents cooperating local processes from racing. The separate
record survives a crash and is never automatically deleted merely because a
process disappeared. It cannot arbitrate arbitrary ROS publishers or a PC.
"""
import fcntl
import json
import os
from pathlib import Path
import time
import stat
from contextlib import contextmanager
from framework.persistence import write_json

class OwnershipConflict(RuntimeError):pass

class MotionOwnership:
 def __init__(self,root):
  self.root=Path(root);self.lock_path=self.root/'motion_owner.lock';self.record_path=self.root/'motion_owner.json';self.handle=None;self.task_id=None
 def _verify_lock_file(self,fd):
  """Reject an unlinked, replaced, multiply-linked, or non-regular lock.

  This detects changes already visible at the check; it cannot make a
  hostile directory owner unable to replace the entry after the check.
  """
  try:
   held=os.fstat(fd);entry=os.stat(self.lock_path,follow_symlinks=False)
   if (not stat.S_ISREG(held.st_mode) or held.st_nlink!=1 or
       not stat.S_ISREG(entry.st_mode) or
       (held.st_dev,held.st_ino)!=(entry.st_dev,entry.st_ino)):
    raise OwnershipConflict('运动锁文件已变化，无法安全处理')
  except OSError as exc:
   raise OwnershipConflict('无法核对运动锁，不能自动处理') from exc
 def _open_lock(self):
  try:
   fd=os.open(self.lock_path,os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW,0o600)
  except OSError as exc:
   raise OwnershipConflict('无法安全打开运动锁') from exc
  try:
   fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
   self._verify_lock_file(fd)
   return os.fdopen(fd,'r+')
  except BlockingIOError as exc:
   os.close(fd);raise OwnershipConflict('另一进程持有运动所有权') from exc
  except BaseException:
   os.close(fd);raise
 def inspect(self):
  try:
   row=json.loads(self.record_path.read_text())
   if not isinstance(row,dict) or not isinstance(row.get('task_id'),str) or not row['task_id']:raise ValueError('invalid owner record')
   if 'process_group' not in row:raise ValueError('missing process group state')
   phase=row.get('phase');group=row['process_group']
   if phase not in ('preparing','launching','active'):raise ValueError('invalid owner phase')
   if group is not None and (type(group) is not int or group<=0):raise ValueError('invalid process group')
   if phase in ('preparing','launching') and group is not None:raise ValueError('contradictory owner record')
   return {'state':'reserved','record':row,'proof_of_stop':False}
  except FileNotFoundError:return {'state':'free','record':None,'proof_of_stop':False}
  except (OSError,ValueError,TypeError):return {'state':'unreadable','record':None,'proof_of_stop':False}
 @contextmanager
 def recovery_guard(self,task_id):
  """Protect one recovery write from a cooperating live motion owner.

  This narrow guard is not a service-wide writer lease.  Hold it across the
  recovery write; a missing, replaced, or locked file is not proof of stop.
  """
  fd=None
  try:
   try:
    fd=os.open(self.lock_path,os.O_RDWR|os.O_CLOEXEC|os.O_NOFOLLOW)
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    held=os.fstat(fd);entry=os.stat(self.lock_path,follow_symlinks=False)
    if (not stat.S_ISREG(held.st_mode) or held.st_nlink!=1 or
        (held.st_dev,held.st_ino)!=(entry.st_dev,entry.st_ino)):
     raise OwnershipConflict('运动锁文件已变化，无法安全恢复')
    owner=self.inspect()
    if owner['state']!='reserved' or owner['record']['task_id']!=task_id:
     raise OwnershipConflict('运动所有权与待恢复任务不匹配')
   except BlockingIOError as exc:
    raise OwnershipConflict('另一进程仍持有运动锁') from exc
   except OSError as exc:
    raise OwnershipConflict('无法核对运动锁，不能自动恢复') from exc
   yield
  finally:
   if fd is not None:os.close(fd)
 def acquire(self,task_id,task):
  if self.handle is not None:raise OwnershipConflict('当前管理器已有运动所有权记录')
  f=self._open_lock()
  try:
   if self.inspect()['state']!='free':raise OwnershipConflict('存在未释放的运动所有权记录，请先核对停车及遗留进程')
   write_json(self.record_path,{'schema_version':1,'task_id':task_id,'task':task,'phase':'preparing','owner_pid':os.getpid(),'created_unix_s':time.time(),'process_group':None})
   self._verify_lock_file(f.fileno())
   self.handle=f;self.task_id=task_id
  except BaseException:
   f.close();raise
 def update(self,phase,process_group=None):
  if self.handle is None:raise OwnershipConflict('未持有运动所有权')
  self._verify_lock_file(self.handle.fileno())
  entry=self.inspect()['record']
  if not entry or entry.get('task_id')!=self.task_id:raise OwnershipConflict('运动所有权记录不匹配')
  old_phase=entry['phase']
  allowed={'preparing':('launching','active'),'launching':('active',),'active':('active',)}
  if phase not in allowed[old_phase]:raise OwnershipConflict('运动所有权阶段不能回退')
  if process_group is not None and (type(process_group) is not int or process_group<=0):raise OwnershipConflict('执行进程组无效')
  if phase=='launching' and process_group is not None:raise OwnershipConflict('启动阶段不能提前填写执行进程组')
  if old_phase=='active' and entry['process_group']!=process_group:raise OwnershipConflict('已记录的执行进程组不能被覆盖')
  entry.update(phase=phase,process_group=process_group,updated_unix_s=time.time());write_json(self.record_path,entry)
  self._verify_lock_file(self.handle.fileno())
 def adopt_for_ack(self,task_id):
  if self.handle is not None:
   if self.task_id!=task_id:raise OwnershipConflict('运动所有权属于另一任务')
   self._verify_lock_file(self.handle.fileno())
   return
  f=self._open_lock()
  try:
   entry=self.inspect()['record']
   if not entry or entry.get('task_id')!=task_id:raise OwnershipConflict('遗留运动所有权与任务不匹配')
   self._verify_lock_file(f.fileno())
   self.handle=f;self.task_id=task_id
  except BaseException:
   f.close();raise
 def release(self,*,confirmed_stopped=False,never_launched=False,group_gone=False):
  if self.handle is None:return
  self._verify_lock_file(self.handle.fileno())
  entry=self.inspect()['record']
  if not entry or entry.get('task_id')!=self.task_id:raise OwnershipConflict('运动所有权记录不匹配，未释放')
  if not (never_launched is True and entry['phase']=='preparing' and entry['process_group'] is None) and not (confirmed_stopped is True and group_gone is True):
   raise OwnershipConflict('停车或执行进程退出未确认，保留运动所有权')
  self.record_path.unlink()
  fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(fd)
  finally:os.close(fd)
  self.handle.close();self.handle=None;self.task_id=None
 def close_without_release(self):
  if self.handle is not None:self.handle.close();self.handle=None;self.task_id=None
