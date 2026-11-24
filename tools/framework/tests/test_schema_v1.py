"""Contract tests use fixed fixtures only; no devices or network."""
import copy
import math
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.schema_v1 import (validate_legacy_task_request,validate_task_request,validate_skill_request,
    validate_skill_result,validate_observation,validate_world_snapshot,validate_task_event,validate_speech_receipt)
from framework.lifecycle import transition_allowed,project_task,stop_ack_required
from framework.result_contract import normalize,validate_terminal,bind_task_id

def task():
 return {'schema_version':1,'request_id':'request-1','source':'web','task_type':'find_object','target':'bottle',
  'map_id':'map-a','map_revision':'sha256-a','bounds':{'frame_id':'map','reference_pose':[0,0,0],'unit':'m','forward_m':6,'left_m':1,'right_m':9},
  'return_policy':'task_departure','completion_requirements':{'target_confirmed':True,'photo':True,'depth':True,'map_position':True,'return':True,'stop':True},
  'execution_budget':{'max_seconds':600,'max_observations':22,'max_replans':2},
  'confirmation_context':{'service_instance_id':'service-a','plan_digest':'digest','map_revision':'sha256-a','confirmed_unix_s':100.0}}

def observation():
 return {'schema_version':1,'observation_id':'obs-1','task_id':'task-a','map_revision':'map-a',
  'device':'d455','source_stamp_ns':100,'received_monotonic_s':5.,'frame_id':'camera',
  'target':'bottle','score':.65,'box_xyxy':[0,0,100,120],'depth_m':1.,'depth_reason':None,
  'map_position':[1,2,0.5],'position_reason':None,'tf_stamp_ns':100}

def test_legacy_request_preserves_existing_web_shape_and_rejects_unsafe_inputs():
 valid={'task':'map_room','request_id':'request-1','allow_motion':True,'new_map_confirmed':True,'mapping':{'mode':'rectangle','forward':6,'left':1,'right':9}}
 assert validate_legacy_task_request(valid)==valid
 for changed in ({'schema_version':2},{'schema_version':True},{'task':['map_room']},{'unrecognized':'ignored'},
                 {'mapping':{'forward':math.nan}},{'mapping':{'right':float('inf')}},{'mapping':{'left':True}},
                 {'mapping':{'mode':'rectangle','right':-1}},{'allow_motion':1},{'new_map_confirmed':False}):
  bad=dict(valid,**changed)
  with pytest.raises(ValueError):validate_legacy_task_request(bad)

def test_planned_task_context_is_structural_only_and_bounds_are_explicit():
 value=task();assert validate_task_request(value)==value
 for field,bad in [('schema_version',True),('task_type',['find_object']),('source','unknown'),('return_policy','free'),('map_id',None)]:
  v=copy.deepcopy(value);v[field]=bad
  with pytest.raises(ValueError):validate_task_request(v)
 for field,bad in [('forward_m',float('nan')),('left_m',True),('right_m',-9),('unit','cm')]:
  v=copy.deepcopy(value);v['bounds'][field]=bad
  with pytest.raises(ValueError):validate_task_request(v)
 v=copy.deepcopy(value);v['confirmation_context']['map_revision']='other'
 with pytest.raises(ValueError):validate_task_request(v)
 v=copy.deepcopy(value);v['return_policy']='confirmed_named_place'
 with pytest.raises(ValueError):validate_task_request(v)
 v['return_place_id']='door';assert validate_task_request(v)==v

def test_future_skill_rejects_external_ownership_and_unregistered_parameters():
 req={'schema_version':1,'task_id':'a','skill_id':'navigate_to','invocation_id':'i','map_revision':'m','deadline':100.,'typed_parameters':{'frame_id':'map','pose':[1,2,0]}}
 assert validate_skill_request(req)==req
 with pytest.raises(ValueError):validate_skill_request(dict(req,motion_owner='model'))
 assert validate_skill_request(dict(req,motion_owner='internal'),trusted_internal=True)
 with pytest.raises(ValueError):validate_skill_request(dict(req,typed_parameters={'frame_id':'map','pose':[1,2,float('nan')]}))
 with pytest.raises(ValueError):validate_skill_request(dict(req,skill_id='send_velocity'))
 with pytest.raises(ValueError):validate_skill_request(dict(req,typed_parameters={'frame_id':'map','pose':[1,2,0],'command':'shell'}))

def test_observation_requires_reasons_and_time_for_valid_position():
 value=observation();assert validate_observation(value)==value
 for changed in ({'score':float('nan')},{'source_stamp_ns':True},{'box_xyxy':[1,1,0,2]},
                 {'depth_m':None},{'map_position':None},{'tf_stamp_ns':None}):
  bad=dict(value,**changed)
  with pytest.raises(ValueError):validate_observation(bad)
 missing=dict(value,depth_m=None,depth_reason='not_measured',map_position=None,position_reason='no_tf',tf_stamp_ns=None)
 assert validate_observation(missing)==missing

def test_world_speech_and_skill_outcomes_remain_distinct():
 world={'schema_version':1,'map_id':'m','map_revision':'r','pose_frame_id':'map','measured_pose':[0,0,0],'pose_age_s':0.,'localization_quality':'not_evaluated','activity_bounds':[0,6,-9,1], 'departure_pose':[0,0,0],'task_id':'a','sensor_health':{},'observed_unix_s':100.}
 assert validate_world_snapshot(world)==world
 with pytest.raises(ValueError):validate_world_snapshot(dict(world,map_revision=None))
 with pytest.raises(ValueError):validate_world_snapshot(dict(world,pose_age_s=None))
 with pytest.raises(ValueError):validate_world_snapshot(dict(world,pose_frame_id=None))
 with pytest.raises(ValueError):validate_world_snapshot(dict(world,sensor_health={'x':float('nan')}))
 receipt={'schema_version':1,'announcement_id':'1','event_reference':'event1','queued_at':1.,'play_started_at':2.,'play_finished_at':3.,'outcome':'played','device':'null','error_code':None}
 assert validate_speech_receipt(receipt)==receipt
 with pytest.raises(ValueError):validate_speech_receipt(dict(receipt,play_finished_at=1.))
 with pytest.raises(ValueError):validate_speech_receipt(dict(receipt,error_code='OUTPUT_FAILED'))
 result={'schema_version':1,'task_id':'a','skill_id':'observe_target','invocation_id':'i','outcome':'failed','code':'NOT_FOUND','reason':None,'evidence':{},'artifacts':[],'returned':None,'stopped_verified':None}
 assert validate_skill_result(result)==result
 with pytest.raises(ValueError):validate_skill_result(dict(result,stopped_verified=1))
 with pytest.raises(ValueError):validate_skill_result(dict(result,evidence={'bad':float('inf')}))

def test_three_state_machines_and_unknown_stop_are_separate():
 assert transition_allowed('task','RUNNING','CANCELLING')
 assert not transition_allowed('task','CANCELLING','SUCCEEDED')
 assert transition_allowed('skill','RUNNING','CANCELLING')
 assert transition_allowed('device','READY','DEGRADED')
 with pytest.raises(ValueError):transition_allowed('task','READY','RUNNING')
 t={'state':'finished','task':'find_object','result':{'returned':True}}
 assert project_task(t)['state']=='STOP_UNVERIFIED' and stop_ack_required(t)
 t['operator_stop_ack']=True
 assert not stop_ack_required(t) and project_task(t)['state']=='STOP_UNVERIFIED'
 t={'state':'finished','task':'map_room','result':{'stopped_verified':True,'returned':True,'saved':True,'mapping_complete':False}}
 assert project_task(t)['state']=='PARTIAL'

def test_ambiguous_or_contradictory_facts_never_become_confirmed_success():
 with pytest.raises(ValueError):validate_terminal({'result_schema_version':2})
 with pytest.raises(ValueError):validate_terminal({'photo':{'saved':True}})
 with pytest.raises(ValueError):validate_terminal({'perception_result':{'target_confirmed':'true'}})
 with pytest.raises(ValueError):validate_terminal({'stopped_verified':True,'other':{'bad':float('nan')}})
 old=normalize({'returned':True,'stopped_verified':True},'find_object')
 assert old['capabilities_result']['photo_saved'] is None
 result={'returned':True,'stopped_verified':True,'photo':{'saved':'/tmp/photo'},'perception_result':{'target_confirmed':False}}
 normalized=normalize(result,'find_object')
 assert normalized['failure']['code']=='CAPTURE_UNCONFIRMED' and normalized['capabilities_result']['photo_confirmed'] is False
 assert project_task({'state':'finished','task':'find_object','result':result})['state']=='PARTIAL'

def test_unproven_photo_and_incomplete_handoff_never_project_success():
 base={'returned':True,'stopped_verified':True,'photo':{'saved':'/tmp/photo'}}
 for perception in ({}, {'target_confirmed':True}, {'map_position_confirmed':True},
                    {'recognized_and_photographed':True}):
  result=dict(base,perception_result=perception)
  normalized=normalize(result,'find_object')
  assert normalized['failure']['code']=='CAPTURE_UNCONFIRMED'
  assert normalized['capabilities_result']['photo_saved'] is True
  assert normalized['capabilities_result']['photo_confirmed'] is None
  assert project_task({'state':'finished','task':'find_object','result':result})['state']=='PARTIAL'
 verified=dict(base,perception_result={'target_confirmed':True,'map_position_confirmed':True})
 assert normalize(verified,'find_object')['capabilities_result']['photo_confirmed'] is True
 assert project_task({'state':'finished','task':'find_object','result':verified})['state']=='SUCCEEDED'
 for errors in ([{'step':'cancel_navigation'}],None):
  result=dict(verified,cleanup_errors=errors)
  assert normalize(result,'find_object')['failure']['code']=='HANDOFF_UNCONFIRMED'
  assert project_task({'state':'finished','task':'find_object','result':result})['state']=='FAILED'

def test_terminal_identity_and_legacy_compatibility():
 result={'stopped_verified':True}
 bound=bind_task_id(result,'task-a')
 assert 'task_id' not in result and validate_terminal(bound,'task-a')==bound
 assert validate_terminal(result,'task-a')==result  # explicit legacy-unbound
 with pytest.raises(ValueError):validate_terminal(bound,'task-b')
 with pytest.raises(ValueError):bind_task_id(result,'')

def test_event_contract_checks_sequence_and_version():
 event={'schema_version':1,'service_instance_id':None,'task_id':'t','sequence':1,'event_code':'progress','phase':'mapping','source':'task_manager','source_stamp':100.,'severity':'info','result_reference':None}
 assert validate_task_event(event)==event
 for changed in ({'schema_version':True},{'sequence':False},{'source_stamp':float('nan')},{'severity':'criticalish'},{'extra':'x'}):
  with pytest.raises(ValueError):validate_task_event(dict(event,**changed))
