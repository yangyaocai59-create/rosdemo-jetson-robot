"""Per-mission view ledger. Tracks repeated viewpoints, not guaranteed coverage."""
import copy,math

def valid_pose(pose):
 try:
  return (isinstance(pose,(list,tuple)) and len(pose)==3 and
          all(type(x) in (int,float) and math.isfinite(x) for x in pose))
 except OverflowError:return False

class ViewLedger:
 def __init__(self,max_views=200):
  if type(max_views) is not int or not 1<=max_views<=10000:raise ValueError('invalid view limit')
  self.views=[];self.max_views=max_views
 def seen(self,pose):
  if not valid_pose(pose):raise ValueError('invalid view pose')
  return any(math.dist(pose[:2],v['pose'][:2])<.25 and abs(math.remainder(pose[2]-v['pose'][2],2*math.pi))<.18 for v in self.views)
 def add(self,pose,stamps):
  if not valid_pose(pose):raise ValueError('invalid view pose')
  if not isinstance(stamps,(list,tuple)):raise ValueError('invalid view stamps')
  unique=sorted({stamp for stamp in stamps if type(stamp) is int and stamp>0})
  if len(unique)<3:return False
  self.views.append({'pose':list(pose),'first_source_stamp_ns':unique[0],'last_source_stamp_ns':unique[-1],'frames':len(unique)})
  self.views=self.views[-self.max_views:];return True
 def summary(self):return {'views':copy.deepcopy(self.views),'complete_visual_coverage':False,'note':'Same-mission fresh viewpoints only; hidden surfaces and occlusion are not considered observed.'}
