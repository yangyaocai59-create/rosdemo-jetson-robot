"""Ephemeral, per-task confirmed observation; never a historical target cache."""
import copy
import threading
import time

from framework.schema_v1 import validate_observation


class ObservationStore:
 def __init__(self,task_id,map_revision,target,*,clock=time.monotonic,wall_ns=time.time_ns):
  if not all(isinstance(x,str) and x for x in (task_id,map_revision,target)):raise ValueError('identity required')
  self.task_id=task_id;self.map_revision=map_revision;self.target=target
  self.clock=clock;self.wall_ns=wall_ns;self.lock=threading.RLock();self.current=None;self.last_stamp=0

 def invalidate(self,stamp_ns=None):
  with self.lock:
   self.current=None
   if stamp_ns is None:stamp_ns=self.wall_ns()
   if type(stamp_ns) is int and stamp_ns>self.last_stamp:self.last_stamp=stamp_ns

 def put(self,observation,candidate,decision):
  with self.lock:
   try:
    validate_observation(observation)
    if (observation['task_id']!=self.task_id or observation['map_revision']!=self.map_revision
        or observation['target']!=self.target):raise ValueError('observation identity mismatch')
    if (not isinstance(candidate,dict) or candidate.get('stamp_ns')!=observation['source_stamp_ns']
        or candidate.get('frame_id')!=observation['frame_id']
        or candidate.get('box_xyxy')!=observation['box_xyxy']):raise ValueError('candidate and observation differ')
    if not isinstance(decision,dict) or decision.get('decision') not in ('center','capture'):
     raise ValueError('observation cannot authorize action')
    if decision['decision']=='capture' and decision.get('confirmed') is not True:raise ValueError('confirmation missing')
    if observation['source_stamp_ns']<=self.last_stamp:raise ValueError('old observation cannot revive')
    self._check_age(observation)
    self.current={'observation':copy.deepcopy(observation),'decision':copy.deepcopy(decision)}
    self.last_stamp=observation['source_stamp_ns']
    return copy.deepcopy(self.current)
   except Exception:
    self.current=None
    self.last_stamp=max(self.last_stamp,self.wall_ns())
    raise

 def _check_age(self,observation):
  received=self.clock()-observation['received_monotonic_s'];source=self.wall_ns()-observation['source_stamp_ns']
  if not 0<=received<=1.0 or not 0<=source<=1_000_000_000:raise ValueError('observation stale')

 def get(self,observation_id,*,require_capture=False,check_age=True):
  with self.lock:
   if self.current is None or self.current['observation']['observation_id']!=observation_id:raise ValueError('observation no longer current')
   if check_age:self._check_age(self.current['observation'])
   if require_capture and (self.current['decision']['decision']!='capture' or self.current['decision']['confirmed'] is not True):
    raise ValueError('observation not confirmed for capture')
   return copy.deepcopy(self.current)

 def consume(self,observation_id,expected):
  with self.lock:
   if self.current is None or self.current['observation']['observation_id']!=observation_id or self.current!=expected:
    raise ValueError('observation changed during capture')
   self.current=None
