"""Typed cross-process projection of the existing goal ledger, without ROS."""
import copy
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.navigation_observation import (NavigationObservationTracker,from_transport_report,
    navigation_idle,validate_navigation,execution_phase)
from framework.authority_protocol import AuthorityError
from skills.navigation_goal import NavigationGoalLedger


def project(ledger,count=0):
    return from_transport_report(dict(schema_version=1,task_id='task',closed=False,
        scope='task_local_action_identity',goal_count=count,current=ledger.snapshot(),errors=[],
        motion_authorization=False,stopped_verified=None,cross_process_ownership_proven=False))


def test_pending_and_cancel_ack_are_not_terminal_or_stop_evidence():
    ledger=NavigationGoalLedger();tracker=NavigationObservationTracker('task')
    initial=project(ledger);tracker.observe(initial)
    assert navigation_idle(initial,'task')
    key=('task','navigate-1','01'*16);ledger.begin(*key)
    assert not navigation_idle(tracker.observe(project(ledger,1)),'task')
    ledger.submission_timeout(*key)
    assert not navigation_idle(tracker.observe(project(ledger,1)),'task')
    ledger.submission_result(*key,True);ledger.request_cancel(*key);ledger.cancel_result(*key,True)
    row=tracker.observe(project(ledger,1));assert not navigation_idle(row,'task')
    ledger.terminal(*key,5)
    final=tracker.observe(project(ledger,1));assert navigation_idle(final,'task')
    assert 'stopped_verified' not in final
    final['goal']['state']='active'
    assert tracker.latest['goal']['state']=='terminal'


def test_unresolved_previous_goal_or_skipped_goal_cannot_be_replaced():
    ledger=NavigationGoalLedger();tracker=NavigationObservationTracker('task')
    tracker.observe(project(ledger));ledger.begin('task','navigate-1','01'*16)
    row=project(ledger,1);tracker.observe(row)
    newer=copy.deepcopy(row);newer['goal_count']=2;newer['goal']['invocation_id']='navigate-2';newer['goal']['goal_id']='02'*16
    with pytest.raises(ValueError,match='unresolved'):tracker.observe(newer)
    newer['goal_count']=3;newer['goal']['invocation_id']='navigate-3'
    with pytest.raises(ValueError,match='sequence'):tracker.observe(newer)


def test_tracker_requires_empty_start_and_remembers_every_used_uuid():
    tracker=NavigationObservationTracker('task');ledger=NavigationGoalLedger()
    tracker.observe(project(ledger))
    for i in (1,2):
        key=('task','navigate-'+str(i),('%02x'%i)*16);ledger.begin(*key)
        tracker.observe(project(ledger,i));ledger.submission_result(*key,False);tracker.observe(project(ledger,i))
    reused=project(ledger,2);reused['goal_count']=3;reused['goal'].update(invocation_id='navigate-3',goal_id='01'*16)
    with pytest.raises(ValueError,match='reused'):tracker.observe(reused)
    with pytest.raises(ValueError,match='initial'):NavigationObservationTracker('task').observe(project(ledger,2))


@pytest.mark.parametrize('change',[
    {'schema_version':True},{'goal_count':True},{'goal_count':4097},{'error_count':17},
    {'closed':0},{'task_id':'other'},{'extra':'field'}, {'goal_count':1},
])
def test_strict_bounded_envelope(change):
    value=project(NavigationGoalLedger());value.update(change)
    with pytest.raises(ValueError):validate_navigation(value,'task')


@pytest.mark.parametrize('change',[
    {'terminal_status':True},{'accepted':False},{'submission_uncertain':True},
    {'state':'unknown'},{'cancel_accepted':True},{'goal_id':'fake'},
    {'invocation_id':'navigate-2'},{'cancel_requested':1},
])
def test_goal_flags_and_actual_uuid_are_consistent(change):
    ledger=NavigationGoalLedger();key=('task','navigate-1','ab'*16)
    ledger.begin(*key);ledger.submission_result(*key,True);ledger.terminal(*key,4)
    value=project(ledger,1);value['goal'].update(change)
    with pytest.raises(ValueError):validate_navigation(value,'task')


def test_terminal_cannot_reopen_and_errors_cannot_be_forgotten():
    ledger=NavigationGoalLedger();tracker=NavigationObservationTracker('task');tracker.observe(project(ledger))
    key=('task','navigate-1','ab'*16);ledger.begin(*key);ledger.submission_result(*key,True);ledger.terminal(*key,4)
    value=project(ledger,1);tracker.observe(value)
    changed=copy.deepcopy(value);changed['goal'].update(state='active',terminal_status=None)
    with pytest.raises(ValueError,match='terminal'):tracker.observe(changed)
    value['error_count']=1;tracker.observe(value)
    assert not navigation_idle(value,'task')
    value['error_count']=0
    with pytest.raises(ValueError,match='forgotten'):tracker.observe(value)


def test_lingering_local_handle_cannot_extend_navigation_after_actual_terminal():
    ledger=NavigationGoalLedger();key=('task','navigate-1','ab'*16)
    ledger.begin(*key);ledger.submission_result(*key,True)
    assert execution_phase('NAVIGATING',True,project(ledger,1),'task')=='NAVIGATING'
    with pytest.raises(AuthorityError,match='UNRESOLVED_GOAL'):
        execution_phase('CAPTURING',True,project(ledger,1),'task')
    ledger.terminal(*key,4)
    assert execution_phase('RETURNING',True,project(ledger,1),'task')=='OBSERVING'
    assert execution_phase('FINALIZING',False,project(ledger,1),'task')=='FINALIZING'
