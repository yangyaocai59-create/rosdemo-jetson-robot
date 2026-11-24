import copy
import sys
import threading
import time
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from skills.search_flow import SearchContext,run_search as run_current_search
from framework.policy import POLICY

def strict_policy():
    policy=copy.deepcopy(POLICY)
    policy['search']['recognition']['mode']='strict'
    policy['search']['capture']['mode']='strict'
    return policy

def run_search(context,handlers,cancel,**kwargs):
    return run_current_search(context,handlers,cancel,policy=strict_policy(),**kwargs)


def context(seconds=3):
    return SearchContext('task-a','map-r1','bottle',(0.,0.,0.),(1.,2.,0.),(-1.,3.,-1.,3.),time.monotonic()+seconds)


def packet(c, identifier='view-1', age=0):
    return {'schema_version':1,'observation_id':identifier,'task_id':c.task_id,'map_revision':c.map_revision,
            'device':'d455','source_stamp_ns':time.time_ns()-int(age*1e9),
            'received_monotonic_s':time.monotonic()-age,'frame_id':'camera','target':c.target,
            'score':.8,'box_xyxy':[2,2,30,40],'depth_m':.8,'depth_reason':None,
            'map_position':[1,2,.5],'position_reason':None,'tf_stamp_ns':time.time_ns()}


def result(req,*,outcome='succeeded',code='OK',evidence=None,stopped=None,returned=None):
    return {'schema_version':1,'task_id':req['task_id'],'skill_id':req['skill_id'],
            'invocation_id':req['invocation_id'],'outcome':outcome,'code':code,'reason':None,
            'evidence':evidence or {},'artifacts':[],'returned':returned,'stopped_verified':stopped}


def stop_evidence(**changes):
    now=time.monotonic()
    return dict({'all_wheels_zero':True,'gate_stopped':True,'feedback_age_s':.1,
                 'feedback_received_monotonic_s':now,'gate_received_monotonic_s':now},**changes)


def fake_handlers(c,*,first_center=False,stale=False,fail=None,stop_bad=False):
    calls=[];views=[0]
    def make(name):
        def handler(req,cancel):
            calls.append((name,req['invocation_id'],dict(req['typed_parameters'])))
            if fail==name:return result(req,outcome='failed',code='FAKE_FAILURE')
            if name=='check_readiness':return result(req,evidence={'ready':True})
            if name in ('navigate_to','center_target','return_to_departure','stop_and_verify'):
                evidence=stop_evidence(feedback_age_s=3. if name=='stop_and_verify' and stop_bad else .1)
                if name=='navigate_to':evidence.update(terminal_state='SUCCEEDED',pose_achieved=True,map_revision=c.map_revision)
                if name=='return_to_departure':evidence.update(departure_pose_confirmed=True,map_revision=c.map_revision)
                return result(req,evidence=evidence,stopped=True,returned=name=='return_to_departure')
            if name=='observe_target':
                views[0]+=1
                decision='center' if first_center and views[0]==1 else 'capture'
                return result(req,evidence={'observation':packet(c,'view-'+str(views[0]),2 if stale else 0),
                                            'decision':decision,'confirmed':decision=='capture'})
            if name=='capture_evidence':
                return result(req,evidence={'observation_id':req['typed_parameters']['observation_id'],'photo_validated':True})
        return handler
    names=('check_readiness','navigate_to','observe_target','center_target','capture_evidence','return_to_departure','stop_and_verify')
    return {name:make(name) for name in names},calls


def test_full_fake_flow_reobserves_after_center_and_returns_to_same_context():
    c=context();handlers,calls=fake_handlers(c,first_center=True)
    value=run_search(c,handlers,threading.Event())
    assert value['outcome']=='succeeded' and value['stopped_verified'] is True and value['returned'] is True
    assert [x[0] for x in calls]==['check_readiness','navigate_to','observe_target','center_target','observe_target','capture_evidence','return_to_departure','stop_and_verify']
    assert calls[3][2]['observation_id']=='view-1' and calls[5][2]['observation_id']=='view-2'
    assert len({x[1] for x in calls})==len(calls)
    assert all(row['task_id']==c.task_id for row in value['trace'])


def test_current_two_frame_policy_cannot_start_legacy_flow():
    c=context();handlers,calls=fake_handlers(c,first_center=True)
    with pytest.raises(ValueError,match='requires strict recognition policy'):
        run_current_search(c,handlers,threading.Event())
    assert calls==[]


def test_stale_detection_never_drives_center_or_capture():
    c=context();handlers,calls=fake_handlers(c,first_center=True,stale=True)
    value=run_search(c,handlers,threading.Event())
    assert value['reason']=='OBSERVATION_STALE' and value['stopped_verified'] is True
    assert [x[0] for x in calls]==['check_readiness','navigate_to','observe_target','stop_and_verify']


def test_centering_must_be_followed_by_a_new_observation():
    c=context();handlers,calls=fake_handlers(c,first_center=True)
    prior=[None];original=handlers['observe_target']
    def repeated(req,cancel):
        value=original(req,cancel)
        if prior[0] is None:prior[0]=value['evidence']['observation']
        else:value['evidence']['observation']=prior[0]
        return value
    handlers['observe_target']=repeated
    value=run_search(c,handlers,threading.Event())
    assert value['reason']=='OBSERVATION_NOT_NEW'
    assert not any(x[0]=='capture_evidence' for x in calls)


def test_observation_from_other_task_or_map_cannot_advance():
    c=context();handlers,calls=fake_handlers(c);original=handlers['observe_target']
    def other_task(req,cancel):
        value=original(req,cancel);value['evidence']['observation']['map_revision']='old-map'
        return value
    handlers['observe_target']=other_task
    value=run_search(c,handlers,threading.Event())
    assert value['reason']=='OBSERVATION_IDENTITY_MISMATCH'
    assert not any(x[0]=='capture_evidence' for x in calls)


@pytest.mark.parametrize('failed',['check_readiness','navigate_to','observe_target','capture_evidence','return_to_departure'])
def test_failed_skill_never_turns_into_success_and_requests_stop(failed):
    c=context();handlers,calls=fake_handlers(c,fail=failed)
    value=run_search(c,handlers,threading.Event())
    assert value['outcome']=='failed' and value['stopped_verified'] is True
    assert calls[-1][0]=='stop_and_verify' and 'FAKE_FAILURE' in value['reason']
    assert not value['returned']


def test_unfresh_stop_feedback_cannot_confirm_stopped():
    c=context();handlers,_=fake_handlers(c,stop_bad=True)
    value=run_search(c,handlers,threading.Event())
    assert value['outcome']=='failed' and value['stopped_verified'] is None
    assert value['photo_validated'] and value['returned']


def test_preexisting_wheel_or_gate_evidence_cannot_confirm_stop():
    c=context();handlers,_=fake_handlers(c)
    def old_evidence(req,cancel):
        earlier=time.monotonic()-.2
        return result(req,stopped=True,evidence=stop_evidence(feedback_received_monotonic_s=earlier))
    handlers['stop_and_verify']=old_evidence
    value=run_search(c,handlers,threading.Event())
    assert value['outcome']=='failed' and value['reason']=='STOP_UNVERIFIED'
    assert value['stopped_verified'] is None


def test_stop_skill_failure_preserves_uncertainty_even_after_return():
    c=context();handlers,_=fake_handlers(c,fail='stop_and_verify')
    value=run_search(c,handlers,threading.Event())
    assert value['outcome']=='failed' and value['reason']=='STOP_UNVERIFIED'
    assert value['returned'] is True and value['stopped_verified'] is None


def test_cancel_does_not_skip_busy_handler_or_claim_stop_early():
    c=context();handlers,calls=fake_handlers(c);entered=threading.Event();release=threading.Event()
    def slow(req,cancel):
        calls.append(('navigate_to',req['invocation_id'],{}));entered.set();assert release.wait(2)
        return result(req,stopped=True,evidence=stop_evidence(terminal_state='SUCCEEDED'))
    handlers['navigate_to']=slow;cancel=threading.Event();results=[]
    worker=threading.Thread(target=lambda:results.append(run_search(c,handlers,cancel)),daemon=True)
    worker.start();assert entered.wait(2);cancel.set();time.sleep(.04)
    assert worker.is_alive() and results==[] and not any(x[0]=='stop_and_verify' for x in calls)
    release.set();worker.join(2)
    assert results[0]['outcome']=='cancelled' and results[0]['stopped_verified'] is True
    assert calls[-1][0]=='stop_and_verify'


def test_deadline_waits_for_handler_then_checks_stop():
    c=context(.04);handlers,calls=fake_handlers(c)
    def slow(req,cancel):
        time.sleep(.08)
        return result(req,stopped=True,evidence=stop_evidence(terminal_state='SUCCEEDED'))
    handlers['navigate_to']=slow
    value=run_search(c,handlers,threading.Event(),poll_s=.002)
    assert value['outcome']=='failed' and value['reason']=='TASK_DEADLINE_EXPIRED'
    assert value['stopped_verified'] is True and calls[-1][0]=='stop_and_verify'


def test_out_of_bounds_observation_never_reaches_handlers():
    with pytest.raises(ValueError,match='outside'):
        SearchContext('task-a','map-r1','bottle',(0.,0.,0.),(100.,2.,0.),(-1.,3.,-1.,3.),time.monotonic()+1)


def test_unknown_target_rejected_before_navigation():
    with pytest.raises(ValueError,match='Unsupported target'):
        SearchContext('task-a','map-r1','unknown',(0.,0.,0.),(1.,2.,0.),(-1.,3.,-1.,3.),time.monotonic()+1)
