"""Explicit user-named, map-bound places; never used as object-search shortcuts."""
import fcntl,json,math,re,time
from pathlib import Path
from framework.persistence import write_json
from framework.tf_policy import max_age as max_tf_age

def _finite(value):
 try:return type(value) in (int,float) and math.isfinite(value)
 except OverflowError:return False

class Places:
 def __init__(self,root):self.path=Path(root)/'places.json'
 def rows(self):
  try:return json.loads(self.path.read_text())
  except FileNotFoundError:return []
 def add(self,name,check,confirmed=False):
  if confirmed is not True:raise ValueError('保存位置需要用户确认定位与实物一致')
  if not isinstance(name,str) or not 1<=len(name.strip())<=40:raise ValueError('位置名称长度须为1到40')
  if not isinstance(check,dict):raise ValueError('请先完成新鲜的静止定位检查并核对地图身份')
  now=time.time();stamp=check.get('checked_unix_s')
  pose=check.get('pose');identity=check.get('loaded_map')
  if not isinstance(pose,dict) or not isinstance(identity,dict):raise ValueError('请先完成新鲜的静止定位检查并核对地图身份')
  observed=pose.get('observed_unix_s');source_age=pose.get('source_age_s')
  if (not _finite(stamp) or not 0<=now-stamp<=5 or
      not _finite(observed) or not 0<=now-observed<=2 or observed>stamp or
      not _finite(source_age) or source_age<-.1 or
      max(0.,source_age)+(now-observed)>max_tf_age({}) or pose.get('frame')!='map'):
   raise ValueError('定位观测或源TF无效或已过期，不能保存位置')
  values=[pose.get(k) for k in ('x','y','yaw')]
  digest=identity.get('sha256');prefix=identity.get('prefix')
  if (check.get('ready') is not True or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)
      or not isinstance(prefix,str) or not prefix or identity.get('mode')!='localization'):
   raise ValueError('请先完成新鲜的静止定位检查并核对地图身份')
  if not all(_finite(v) for v in values):raise ValueError('无效位姿')
  # The existing check exposes only the PGM digest. It is not a complete map
  # revision (YAML origin/resolution and live localization are not verified).
  # Keep the legacy field for display, but never advertise this row as a safe
  # navigation destination until a future session-bound revision is available.
  row={'name':name.strip(),'map_prefix':identity['prefix'],'map_sha256':identity['sha256'],'pose':values,'frame':'map','recorded_unix_s':time.time(),'source':'operator_confirmed_live_localization','used_for_object_search':False,
       'map_binding_scope':'preflight_reported_pgm_sha256_only','complete_map_revision_verified':False,
       'live_map_contents_verified':False,'usable_as_navigation_goal':False}
  self.path.parent.mkdir(parents=True,exist_ok=True)
  # Atomic rename protects readers, but does not serialize two independent
  # read/modify/write callers. A stable separate lock also coordinates another
  # process using this class; it is released automatically on process exit.
  with (self.path.parent/'.places.lock').open('a+b') as lock:
   try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:raise ValueError('位置记录正在更新，请重新检查定位后重试')
   now=time.time()
   if not 0<=now-stamp<=5 or not 0<=now-observed<=2 or max(0.,source_age)+(now-observed)>max_tf_age({}):
    raise ValueError('定位检查已过期，不能保存位置')
   row['recorded_unix_s']=now
   rows=self.rows();key=(identity['sha256'],name.strip())
   if not isinstance(rows,list) or any(not isinstance(r,dict) or not isinstance(r.get('map_sha256'),str) or not isinstance(r.get('name'),str) for r in rows):
    raise ValueError('位置记录损坏，请先检查文件；不会覆盖')
   if any((r['map_sha256'],r['name'])==key for r in rows):raise ValueError('此地图已有同名位置，不自动覆盖')
   rows.append(row);write_json(self.path,rows)
  return row
