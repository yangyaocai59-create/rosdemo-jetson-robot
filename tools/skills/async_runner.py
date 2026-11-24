"""Cooperative single-invocation runner for injected, non-ROS skill handlers.

Cancellation is a request; a handler that has not returned remains active.
The runner creates no publisher, never asserts a stop, and does not grant motion.
"""
import copy
import threading
import time
from framework.schema_v1 import validate_skill_request,validate_skill_result
from framework.errors import TaskError

class SkillBusy(RuntimeError):pass

class SkillRunner:
 def __init__(self,handlers,clock=time.monotonic):
  self.handlers=dict(handlers);self.clock=clock;self.lock=threading.RLock()
  self.invocation=None;self.cancel_event=None;self.worker=None;self.timer=None
  self.seen_invocation_ids=set()
 def start(self,request):
  validate_skill_request(request,trusted_internal=False)
  name=request['skill_id']
  if name not in self.handlers:raise ValueError('技能无可用适配器')
  remaining=request['deadline']-self.clock()
  if remaining<=0:raise ValueError('技能时限已过期')
  if remaining>86400:raise ValueError('技能时限超过允许范围')
  with self.lock:
   if self.invocation and self.invocation['state'] in ('running','cancelling'):raise SkillBusy('前一技能尚未结束')
   if request['invocation_id'] in self.seen_invocation_ids:raise ValueError('技能调用ID不得重复使用')
   if len(self.seen_invocation_ids)>=4096:raise SkillBusy('技能调用记录已满，请结束该执行上下文')
   self.seen_invocation_ids.add(request['invocation_id'])
   self.cancel_event=threading.Event();self.invocation={'request':copy.deepcopy(request),'state':'running','result':None,'cancel_requested':False}
   self.timer=threading.Timer(max(0.,request['deadline']-self.clock()),self._expire,args=(request['invocation_id'],self.cancel_event));self.timer.daemon=True;self.timer.start()
   self.worker=threading.Thread(target=self._work,args=(copy.deepcopy(request),self.cancel_event),daemon=True);self.worker.start()
  return request['invocation_id']
 def _expire(self,invocation_id,cancel):
  with self.lock:
   if self.invocation and self.cancel_event is cancel and self.invocation['request']['invocation_id']==invocation_id and self.invocation['state']=='running':
    cancel.set();self.invocation.update(state='cancelling',cancel_requested=True,deadline_expired=True)
 def _work(self,request,cancel):
  try:
   result=self.handlers[request['skill_id']](copy.deepcopy(request),cancel)
   validate_skill_result(result)
   for key in ('task_id','skill_id','invocation_id'):
    if result[key]!=request[key]:raise ValueError('技能结果身份不匹配')
  except TaskError as exc:
   result={'schema_version':1,'task_id':request['task_id'],'skill_id':request['skill_id'],'invocation_id':request['invocation_id'],
           'outcome':'interrupted' if cancel.is_set() else 'failed','code':exc.detail['code'],
           'reason':exc.detail['reason'],'evidence':{'error_detail':dict(exc.detail)},'artifacts':[],
           'returned':None,'stopped_verified':None}
  except Exception as exc:
   result={'schema_version':1,'task_id':request['task_id'],'skill_id':request['skill_id'],'invocation_id':request['invocation_id'],
           'outcome':'interrupted' if cancel.is_set() else 'failed','code':'SKILL_HANDLER_ERROR',
           'reason':type(exc).__name__,'evidence':{},'artifacts':[],'returned':None,'stopped_verified':None}
  try:validate_skill_result(result)
  except (ValueError,TypeError,KeyError):
   result={'schema_version':1,'task_id':request['task_id'],'skill_id':request['skill_id'],'invocation_id':request['invocation_id'],
           'outcome':'interrupted' if cancel.is_set() else 'failed','code':'SKILL_RESULT_INVALID',
           'reason':'Invalid structured handler result','evidence':{},'artifacts':[],
           'returned':None,'stopped_verified':None}
  with self.lock:
   if self.invocation and self.cancel_event is cancel and self.invocation['request']['invocation_id']==request['invocation_id']:
    if self.clock()>=request['deadline'] and not cancel.is_set():
     cancel.set();self.invocation.update(cancel_requested=True,deadline_expired=True)
    if cancel.is_set() and result['outcome'] not in ('cancelled','interrupted'):
     result=dict(result,outcome='interrupted',code='CANCEL_NOT_CONFIRMED',reason='取消或时限已触发，但技能未报告取消终态')
    if self.timer:self.timer.cancel()
    self.invocation.update(state='finished',result=result)
 def poll(self,invocation_id):
  with self.lock:
   if not self.invocation or self.invocation['request']['invocation_id']!=invocation_id:raise ValueError('技能调用ID不匹配')
   if self.invocation['state']=='running' and self.clock()>=self.invocation['request']['deadline']:
    self.cancel_event.set();self.invocation.update(state='cancelling',cancel_requested=True,deadline_expired=True)
   return copy.deepcopy(self.invocation)
 def cancel(self,invocation_id):
  with self.lock:
   if not self.invocation or self.invocation['request']['invocation_id']!=invocation_id:raise ValueError('技能调用ID不匹配')
   if self.invocation['state']=='running':
    self.cancel_event.set();self.invocation.update(state='cancelling',cancel_requested=True)
   return copy.deepcopy(self.invocation)
