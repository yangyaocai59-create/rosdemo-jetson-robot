import hashlib
import json
import sys
import threading
import time
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from skills.observation_store import ObservationStore
from skills.bound_adapters import (bound_observation_adapter as current_observation_adapter,
                                  bound_photo_adapter as current_photo_adapter,
                                  bound_center_adapter as current_center_adapter)
from skills.read_only_adapters import readiness_adapter
from skills.capture_process import CaptureProcessProvider
from test_search_flow import context,fake_handlers,packet,strict_policy,run_search
from test_capture_process import Child,fake_signal


def bound_observation_adapter(provider,store):
 return current_observation_adapter(provider,store,policy=strict_policy())

def bound_center_adapter(provider,store):
 return current_center_adapter(provider,store,policy=strict_policy())

def bound_photo_adapter(provider,store,root):
 return current_photo_adapter(provider,store,root,policy=strict_policy())

def test_legacy_adapters_reject_current_two_frame_policy(tmp_path):
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target)
 for create in (lambda:current_observation_adapter(None,store),
                lambda:current_center_adapter(None,store),
                lambda:current_photo_adapter(None,store,tmp_path)):
  with pytest.raises(ValueError,match='require strict recognition policy'):create()


def setup_flow(tmp_path):
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target)
 root=tmp_path/'photos';root.mkdir()
 handlers,calls=fake_handlers(c)
 handlers['check_readiness']=readiness_adapter(lambda _: {'ready':True})
 def observation(_,cancel):
  obs=packet(c);obs['box_xyxy']=[100,100,200,200]
  candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
  camera={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'cx':150.,'width':640}
  frames=[{'status':'ok','stamp_ns':obs['source_stamp_ns']-offset,'objects':[{'label':'bottle','confidence':.8,'depth_z_m':1.,'box_xyxy':obs['box_xyxy']}]} for offset in (100_000_000,50_000_000,0)]
  return {'candidate':candidate,'observation':obs,'camera':camera,'confirmation_frames':frames,'frame_stamp_ns':obs['source_stamp_ns'],'attempt':0,'elapsed_s':1,'max_seconds':600}
 handlers['observe_target']=bound_observation_adapter(observation,store)
 def photo(_,cancel):
  folder=root/'capture';folder.mkdir()
  files={}
  for name in ('color.png','detected.png','aligned_depth_mm.png'):
   content=('fake-bytes-'+name).encode();(folder/name).write_bytes(content)
   files[name]={'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()}
  stamp=time.time_ns()
  meta={'position_status':'estimated','source_stamp_ns':stamp,'frame_id':'camera',
        'detections':{'status':'ok','stamp_ns':stamp,'objects':[{'label':'bottle','confidence':.8,'depth_z_m':1.,'box_xyxy':[100,100,200,200]}]},
        'map_target_position':{'frame_id':'map','x_m':1.,'y_m':2.,'z_m':.5},
        'robot_pose':{'frame_id':'map','x_m':0.,'y_m':0.,'z_m':0.},'files':files}
  (folder/'metadata.json').write_text(json.dumps(meta));return folder
 handlers['capture_evidence']=bound_photo_adapter(photo,store,root)
 return c,store,root,handlers,calls,photo


def test_real_nonmotion_adapters_join_fake_nav_flow(tmp_path):
 c,store,_,handlers,calls,_=setup_flow(tmp_path)
 outcome=run_search(c,handlers,threading.Event())
 assert outcome['outcome']=='succeeded' and outcome['photo_validated'] and outcome['returned']
 assert outcome['stopped_verified'] is True
 assert any(row['skill_id']=='capture_evidence' and row['code']=='PHOTO_VALIDATED' for row in outcome['trace'])
 with pytest.raises(ValueError,match='no longer current'):store.get('view-1')


def test_corrupt_photo_file_cannot_be_accepted(tmp_path):
 c,store,root,handlers,calls,photo=setup_flow(tmp_path)
 def corrupt(obs,cancel):
  folder=photo(obs,cancel);(folder/'color.png').write_bytes(b'tampered');return folder
 handlers['capture_evidence']=bound_photo_adapter(corrupt,store,root)
 outcome=run_search(c,handlers,threading.Event())
 assert outcome['outcome']=='failed' and 'CAPTURE_FAILED' in outcome['reason']
 assert not outcome['photo_validated'] and not outcome['returned']
 assert outcome['trace'][-2]['reason']=='PHOTO_FILE_INVALID'


def test_invalidated_detection_cannot_authorize_inflight_photo(tmp_path):
 c,store,root,handlers,calls,photo=setup_flow(tmp_path)
 def disappeared(obs,cancel):
  folder=photo(obs,cancel);store.invalidate(time.time_ns());return folder
 handlers['capture_evidence']=bound_photo_adapter(disappeared,store,root)
 outcome=run_search(c,handlers,threading.Event())
 assert outcome['outcome']=='failed' and not outcome['photo_validated'] and not outcome['returned']
 assert outcome['trace'][-2]['reason']=='OBSERVATION_CHANGED'
 assert not any(x[0]=='return_to_departure' for x in calls)


def test_old_observation_cannot_revive_after_newer_negative_frame():
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target);obs=packet(c)
 candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
 store.invalidate(obs['source_stamp_ns']+1)
 with pytest.raises(ValueError,match='old observation'):
  store.put(obs,candidate,{'decision':'capture','confirmed':True})
 with pytest.raises(ValueError):store.get(obs['observation_id'])


def test_unconfirmed_or_mismatched_observation_cannot_authorize_capture():
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target);obs=packet(c)
 candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
 with pytest.raises(ValueError,match='confirmation'):
  store.put(obs,candidate,{'decision':'capture','confirmed':False})
 obs['task_id']='other-task'
 with pytest.raises(ValueError,match='identity'):
  store.put(obs,candidate,{'decision':'capture','confirmed':True})


def test_center_invalidates_old_observation_before_trusted_callback():
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target);obs=packet(c)
 candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
 store.put(obs,candidate,{'decision':'center','confirmed':False})
 calls=[]
 def center(req,cancel):
  with pytest.raises(ValueError):store.get(obs['observation_id'])
  calls.append(req['invocation_id']);return {'outcome':'fake'}
 req={'schema_version':1,'task_id':c.task_id,'skill_id':'center_target','invocation_id':'center-a',
      'map_revision':c.map_revision,'deadline':time.monotonic()+2,'typed_parameters':{'observation_id':obs['observation_id']}}
 assert bound_center_adapter(center,store)(req,threading.Event())=={'outcome':'fake'}
 assert calls==['center-a']


def test_single_frame_and_claimed_confirmation_cannot_authorize_capture():
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target);obs=packet(c);obs['box_xyxy']=[100,100,200,200]
 candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
 frame={'status':'ok','stamp_ns':obs['source_stamp_ns'],'objects':[{'label':'bottle','confidence':.8,'depth_z_m':1.,'box_xyxy':obs['box_xyxy']}]}
 camera={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'cx':150.,'width':640}
 data={'candidate':candidate,'observation':obs,'camera':camera,'confirmed':True,'confirmation_frames':[frame],'frame_stamp_ns':obs['source_stamp_ns'],
       'attempt':0,'elapsed_s':1,'max_seconds':600}
 adapter=bound_observation_adapter(lambda *_:data,store)
 req={'schema_version':1,'task_id':c.task_id,'skill_id':'observe_target','invocation_id':'obs-a',
      'map_revision':c.map_revision,'deadline':time.monotonic()+2,'typed_parameters':{'target':c.target,'max_seconds':5}}
 value=adapter(req,threading.Event())
 assert value['evidence']['decision']=='observe_again' and value['evidence']['confirmed'] is False
 with pytest.raises(ValueError):store.get(obs['observation_id'])


def test_empty_new_frame_invalidates_and_prevents_late_revive():
 c=context();store=ObservationStore(c.task_id,c.map_revision,c.target);obs=packet(c)
 candidate={'stamp_ns':obs['source_stamp_ns'],'frame_id':obs['frame_id'],'box_xyxy':obs['box_xyxy']}
 store.put(obs,candidate,{'decision':'capture','confirmed':True})
 newer=time.time_ns()
 data={'candidate':None,'camera':None,'frame_stamp_ns':newer,'attempt':0,'elapsed_s':1,'max_seconds':600}
 adapter=bound_observation_adapter(lambda *_:data,store)
 req={'schema_version':1,'task_id':c.task_id,'skill_id':'observe_target','invocation_id':'obs-a',
      'map_revision':c.map_revision,'deadline':time.monotonic()+2,'typed_parameters':{'target':c.target,'max_seconds':5}}
 assert adapter(req,threading.Event())['evidence']['decision']=='observe_again'
 with pytest.raises(ValueError):store.put(obs,candidate,{'decision':'capture','confirmed':True})


def test_photo_from_outside_output_root_is_rejected(tmp_path):
 c,store,root,handlers,_,photo=setup_flow(tmp_path)
 outside=tmp_path/'outside';outside.mkdir()
 handlers['capture_evidence']=bound_photo_adapter(lambda *_:outside,store,root)
 value=run_search(c,handlers,threading.Event())
 assert value['outcome']=='failed' and not value['photo_validated']
 assert value['trace'][-2]['reason']=='PHOTO_PATH_INVALID'


def test_owned_capture_process_joins_bound_flow_with_fake_process(tmp_path):
 c,store,root,handlers,_,photo=setup_flow(tmp_path)
 child=Child(0)
 def spawn(command,**kw):
  folder=photo('view-1',threading.Event())
  kw['stdout'].write(json.dumps({'saved':str(folder)}))
  return child
 provider=CaptureProcessProvider(c.target,root,tmp_path/'logs',spawn=spawn,signal_group=fake_signal(child))
 handlers['capture_evidence']=bound_photo_adapter(provider,store,root)
 value=run_search(c,handlers,threading.Event())
 assert value['outcome']=='succeeded' and value['photo_validated'] and value['stopped_verified']


def test_cancel_capture_stops_owned_fake_process_before_stop_check(tmp_path):
 c,store,root,handlers,calls,_=setup_flow(tmp_path)
 child=Child();started=threading.Event();cancel=threading.Event();values=[]
 def spawn(*args,**kwargs):started.set();return child
 provider=CaptureProcessProvider(c.target,root,tmp_path/'logs',spawn=spawn,signal_group=fake_signal(child))
 handlers['capture_evidence']=bound_photo_adapter(provider,store,root)
 worker=threading.Thread(target=lambda:values.append(run_search(c,handlers,cancel)),daemon=True)
 worker.start();assert started.wait(2);cancel.set();worker.join(2)
 assert not worker.is_alive() and child.terminated
 assert values[0]['outcome']=='cancelled' and values[0]['stopped_verified'] is True
 assert calls[-1][0]=='stop_and_verify' and not any(row[0]=='return_to_departure' for row in calls)
