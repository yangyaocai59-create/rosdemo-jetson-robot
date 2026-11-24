"""Integration through Manager and fake executor; no ROS or motion."""
import json,sys,tempfile,time
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict
from search_result import describe
from framework.task_summary import summary
from framework.live_telemetry import capture,project

class Process:
 def __init__(self):self.code=None
 def poll(self):return self.code
 def send_signal(self,_):pass

def test_recognition_progress_is_bound_fresh_valid_and_cleared_on_exit(tmp_path):
 p=Process();m=Manager(tmp_path/'state',tmp_path/'photos','unused',lambda *a,**kw:p)
 task_id=m.start({'task':'find_bottle','allow_motion':True,'request_id':'request-1'})['id']
 directory=Path(m.current['directory']);directory.mkdir();now=time.time()
 status={'schema_version':1,'task_id':task_id,'state':'observing','message':'观察',
         'updated_unix_s':now,'evidence_kind':'progress_only',
         'recognition':{'candidate_frames':1,'reason':'FIRST_FRAME'}}
 def poll():
  (directory/'status.json').write_text(json.dumps(status));m.poll()
 try:
  status['updated_unix_s']=now-5;poll();assert 'recognition_progress' not in m.current
  status['updated_unix_s']=now
  poll();assert m.status()['current']['recognition_progress']['candidate_frames']==1
  status['recognition']={'candidate_frames':True,'reason':'bad'};poll()
  assert 'recognition_progress' not in m.current
  status['recognition']={'candidate_frames':2,'reason':'CONFIRMED'};status['task_id']='old-task';poll()
  assert 'recognition_progress' not in m.current
  status['task_id']=None;poll();assert 'recognition_progress' not in m.current
  status['task_id']=task_id;status['updated_unix_s']=now-5;poll()
  assert 'recognition_progress' not in m.current
  status['task_id']=task_id;status['updated_unix_s']=now-20;poll()
  assert 'recognition_progress' not in m.current
  status['updated_unix_s']=now+.01;poll();assert m.current['recognition_progress']['candidate_frames']==2
  status['updated_unix_s']=now-.01;poll();assert 'recognition_progress' not in m.current
  status['updated_unix_s']=now+.02;poll();assert m.current['recognition_progress']['candidate_frames']==2
  p.code=0;(directory/'result.json').write_text(json.dumps({'returned':True,'stopped_verified':True}))
  m.poll();assert 'recognition_progress' not in m.current
 finally:
  if m.log:m.log.close()

def test_task_live_progress_is_bound_to_current_task_and_ages(tmp_path):
 p=Process();m=Manager(tmp_path/'state',tmp_path/'photos','unused',lambda *a,**kw:p)
 task_id=m.start({'task':'find_bottle','allow_motion':True,'request_id':'request-1'})['id']
 directory=Path(m.current['directory']);directory.mkdir();stamp=time.time()
 status={'schema_version':1,'task_id':task_id,'state':'observing','message':'观察',
         'updated_unix_s':stamp,'evidence_kind':'progress_only',
         'live_telemetry':capture(task_id,{'/scan':[{'elapsed_s':9.9}]},10.,stamp)}
 (directory/'status.json').write_text(json.dumps(status));m.poll()
 assert project(m.current,time.monotonic()+.2)['streams']['scan']['receipt_state']=='recent'
 status['live_telemetry']['task_id']='other'
 status['updated_unix_s']=stamp+.01;status['live_telemetry']['observed_unix_s']=stamp+.01
 (directory/'status.json').write_text(json.dumps(status));m.poll()
 assert project(m.current,time.monotonic()+.2) is None
 if m.log:m.log.close()

def test_task_events_have_identity_and_late_feedback_cannot_advance():
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);p=Process();m=Manager(root/'state',root/'photos','unused',lambda *a,**k:p)
  m.service_instance={'instance_id':'service-1'}
  try:
   req={'task':'find_bottle','allow_motion':True,'request_id':'request-1'}
   task_id=m.start(req)['id'];assert m.start(req)['duplicate']
   event=m.events[-1]['event_contract']
   assert event['task_id']==task_id and event['service_instance_id']=='service-1' and event['sequence']==1
   directory=Path(m.current['directory']);directory.mkdir();stamp=time.time()
   def progress(state,when,owner=task_id,version=1):
    (directory/'status.json').write_text(json.dumps({'schema_version':version,'task_id':owner,'state':state,'message':state,'updated_unix_s':when,'evidence_kind':'progress_only'}));m.poll()
   progress('observing',stamp);assert m.current['state']=='observing'
   progress('capturing',stamp-.5);assert m.current['state']=='observing' and m.executor_observation['reason']=='out_of_order'
   progress('capturing',stamp+0.01,owner='other');assert m.current['state']=='observing'
   progress('capturing',stamp+0.02,version=2);assert m.current['state']=='observing'
   progress('finished',stamp+0.03);assert m.current['state']=='observing'
   p.code=0;(directory/'result.json').write_text(json.dumps({'returned':True,'photo':None}));m.poll()
   assert m.current['outcome']['code']=='stop_unverified'
   assert m.status()['current']['lifecycle_contract']['state']=='STOP_UNVERIFIED'
   with pytest.raises(Conflict):m.start(dict(req,request_id='request-2'))
  finally:
   if m.log:m.log.close()

def test_contradictory_photo_results_are_consistent_across_outputs():
 result={'returned':True,'stopped_verified':True,'photo':{'saved':'photo'},'perception_result':{'target_confirmed':False}}
 assert describe(result)['code']=='capture_unconfirmed_returned'
 s=summary({'state':'finished','task':'find_object','result':result})
 assert s['checks'][0]['status']=='未确认' and s['failure']['code']=='CAPTURE_UNCONFIRMED'

def test_unproven_photo_and_failed_handoff_are_consistent_across_views():
 result={'returned':True,'stopped_verified':True,'photo':{'saved':'photo'}}
 assert describe(result)['code']=='capture_unconfirmed_returned'
 s=summary({'state':'finished','task':'find_object','result':result})
 assert s['checks'][0]['status']=='未确认' and s['failure']['code']=='CAPTURE_UNCONFIRMED'
 result.update(perception_result={'target_confirmed':True,'map_position_confirmed':True},
               cleanup_errors=[{'step':'cancel_navigation'}])
 assert describe(result)['code']=='handoff_unconfirmed'
 s=summary({'state':'finished','task':'find_object','result':result})
 assert s['failure']['code']=='HANDOFF_UNCONFIRMED'
 assert '导航取消未确认' in s['next_step']

def test_base_fault_event_and_voice_priority_share_one_fact():
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);m=Manager(root/'state',root/'photos','unused',lambda *a,**k:None)
  m.current={'id':'task-1','state':'finished','task':'find_object','result':{'stopped_verified':True,'returned':False}}
  m._event('base_fault','底盘故障')
  event=m.events[-1]
  assert event['event_contract']['severity']=='error' and event['announcement']['priority']=='urgent'
  assert event['announcement']['text']==event['text']=='底盘故障'

def test_other_task_terminal_never_confirms_stop_or_frees_task():
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);p=Process();m=Manager(root/'state',root/'photos','unused',lambda *a,**k:p)
  req={'task':'find_bottle','allow_motion':True,'request_id':'request-1'}
  try:
   m.start(req);directory=Path(m.current['directory']);directory.mkdir()
   (directory/'result.json').write_text(json.dumps({'task_id':'old-task','returned':True,'stopped_verified':True,'photo':{'saved':'photo'}}))
   p.code=0;m.poll()
   assert m.current['outcome']['code']=='stop_unverified'
   assert '结果任务ID不匹配' in m.current['result']['error']
   with pytest.raises(Conflict):m.start(dict(req,request_id='request-2'))
  finally:
   if m.log:m.log.close()
