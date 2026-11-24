"""On-demand, bounded directory accounting. No deletion or symlink traversal."""
import os,stat,time,threading
from pathlib import Path

class StorageOverview:
 def __init__(self,home=None):
  self.home=Path(home or Path.home());self.lock=threading.Lock();self.cached=None
 def collect(self):
  with self.lock:
   if self.cached and time.time()-self.cached['checked_unix_s']<60:return self.cached
   rows=[]
   for name in ('rosdemo_room_sessions','rosdemo_photos','rosdemo_tasks','rosdemo_jetson_ws/logs','.ros/log'):
    root=self.home/name;stack=[root];count=0;allocated=0;logical=0;errors=0;deadline=time.monotonic()+.5;complete=True;seen=set()
    while stack:
     if time.monotonic()>deadline or count>=20000:complete=False;break
     path=stack.pop()
     try:
      info=path.lstat()
      if stat.S_ISLNK(info.st_mode):continue
      if stat.S_ISDIR(info.st_mode):
       with os.scandir(path) as entries:
        for e in entries:
         if time.monotonic()>deadline or len(stack)+count>=20000:complete=False;break
         stack.append(Path(e.path))
      elif stat.S_ISREG(info.st_mode):
       identity=(info.st_dev,info.st_ino)
       if identity in seen:continue
       seen.add(identity);count+=1;logical+=info.st_size;allocated+=info.st_blocks*512
     except FileNotFoundError:
      if path!=root:errors+=1
     except OSError:errors+=1
    rows.append({'directory':name,'allocated_mib':round(allocated/1024**2,1),'logical_mib':round(logical/1024**2,1),'files_counted':count,'complete':complete and errors==0,'read_errors':errors})
   self.cached={'checked_unix_s':time.time(),'directories':rows,'motion_submitted':False,'deletion_supported':False,'note':'按需统计，缓存60秒；不跟随符号链接。未完成的统计仅为下限，不应据此删除数据。'}
   return self.cached
