"""Saved-map catalog; opaque IDs, no arbitrary filesystem input or motion."""
import hashlib, io, json, math, os, tempfile, threading
from pathlib import Path
from PIL import Image

class MapCatalog:
 def __init__(self,root,annotations=None):
  self.root=Path(root).resolve();self.annotations=Path(annotations) if annotations else None;self.lock=threading.RLock()
 def labels(self):
  if self.annotations is None or not self.annotations.exists():return {}
  try:
   data=json.loads(self.annotations.read_text())
   if not isinstance(data,dict) or any(not isinstance(v,dict) for v in data.values()):raise ValueError('invalid format')
   return data
  except (OSError,ValueError) as e:raise ValueError('地图名称记录无法读取，保留原文件，请查看诊断') from e
 def annotate(self,payload):
  if self.annotations is None:raise ValueError('地图备注未配置')
  if set(payload)-{'map_id','label','note','favorite'}:raise ValueError('仅允许修改名称、备注和常用标记')
  label=payload.get('label','');note=payload.get('note','');favorite=payload.get('favorite',False)
  if not isinstance(label,str) or len(label)>40 or any(ord(c)<32 for c in label):raise ValueError('名称最多40字，不允许控制字符')
  if not isinstance(note,str) or len(note)>500 or any(ord(c)<32 and c!='\n' for c in note):raise ValueError('备注最多500字')
  if not isinstance(favorite,bool):raise ValueError('常用标记须为布尔值')
  with self.lock:
   if not any(row['id']==payload.get('map_id') for row in self.entries()):raise ValueError('地图不存在，请刷新列表')
   data=self.labels();data[payload['map_id']]={'label':label.strip(),'note':note.strip(),'favorite':favorite}
   self.annotations.parent.mkdir(parents=True,exist_ok=True)
   fd,path=tempfile.mkstemp(prefix='.map-labels-',dir=self.annotations.parent)
   try:
    with os.fdopen(fd,'w') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(path,self.annotations)
   finally:
    if os.path.exists(path):os.unlink(path)
   return {'map_id':payload['map_id'],**data[payload['map_id']],'motion_submitted':False}
 def entries(self):
  rows=[]
  for path in self.root.glob('*/latest_saved.json'):
   try:
    if not path.resolve().is_relative_to(self.root):continue
    s=json.loads(path.read_text());prefix=Path(s['map_prefix']).resolve()
    if prefix.parent!=path.parent.resolve():continue
    available=all(Path(str(prefix)+ext).is_file() and not Path(str(prefix)+ext).is_symlink() for ext in ('.yaml','.pgm','.data','.posegraph'))
    rows.append(dict(id=hashlib.sha256(str(path.resolve()).encode()).hexdigest(),name=path.parent.name,saved_unix_s=path.stat().st_mtime,map_prefix=str(prefix),mode=s.get('mode'),rectangle=s.get('rectangle'),complete=s.get('mapping_complete',False),returned=s.get('return_state')=='SUCCEEDED',available=available,saved_metadata=str(path),start_pose=s.get('start_pose'),last_pose=s.get('last_pose')))
   except (OSError,ValueError,KeyError,TypeError):continue
  labels=self.labels()
  for row in rows:
   saved=labels.get(row['id'],{})
   row.update({k:saved[k] for k in ('label','note','favorite') if k in saved})
  return sorted(rows,key=lambda x:(bool(x.get('favorite')),x['saved_unix_s']),reverse=True)
 def resolve(self,key):
  row=next((r for r in self.entries() if r['id']==key),None)
  if row is None:raise ValueError('地图不存在，请刷新列表')
  if not row['available']:raise ValueError('地图文件不完整，无法使用')
  return row
 def preview(self,key):
  row=self.resolve(key)
  with Image.open(row['map_prefix']+'.pgm') as im:
   im.thumbnail((640,640));out=io.BytesIO();im.save(out,format='PNG');return out.getvalue()
 def selection(self,payload):
  row=self.resolve(payload.get('map_id'))
  if payload.get('pose_confirmed') is not True:raise ValueError('请确认定位初值是车辆当前的大致位置与朝向')
  pose=payload.get('initial_pose')
  if not isinstance(pose,list) or len(pose)!=3 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in pose):raise ValueError('定位初值须为有限的x、y、yaw三个数值')
  return row,pose
