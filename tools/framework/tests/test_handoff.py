import copy
import sys
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.handoff import evaluate_handoff


def evidence():
 return {'task_id':'task-a','handoff_requested_monotonic_s':10.,'new_goals_disabled':True,'heartbeat_disabled':True,
         'goal':{'issued':True,'id':'goal-1','pending_acceptance':False,'terminal_status':5,
                 'issued_monotonic_s':9.,'terminal_received_monotonic_s':10.1},
         'supervisor':{'pause_acknowledged':True,'enabled':False,'received_monotonic_s':10.55},
         'wheels':[{'received_monotonic_s':t,'velocity':[0.,0.,0.,0.]} for t in (10.,10.15,10.30,10.45,10.6)],
         'executor_exited':True,'process_group_gone':True,'legacy_locks_free':True}


def test_handoff_requires_full_evidence_and_never_proves_remote_sources_absent():
 result=evaluate_handoff('task-a',evidence(),10.65)
 assert result['can_release'] is True and result['all_remote_sources_absent_proven'] is False
 assert result['motion_submitted'] is False


@pytest.mark.parametrize('field,bad,reason',[
 ('task_id','other','TASK_ID_MISMATCH'),('new_goals_disabled',False,'NEW_GOALS_NOT_DISABLED'),
 ('heartbeat_disabled',False,'HEARTBEAT_NOT_DISABLED'),('executor_exited',False,'EXECUTOR_STILL_RUNNING_OR_UNKNOWN'),
 ('process_group_gone',False,'PROCESS_GROUP_STILL_RUNNING_OR_UNKNOWN'),('legacy_locks_free',False,'LEGACY_LOCKS_NOT_CONFIRMED_FREE')])
def test_every_handoff_phase_is_required(field,bad,reason):
 value=evidence();value[field]=bad
 result=evaluate_handoff('task-a',value,10.65)
 assert not result['can_release'] and reason in result['reasons']


def test_cancel_acceptance_or_late_goal_never_equals_terminal():
 for change in ({'pending_acceptance':True},{'terminal_status':3},{'id':''},{'issued_monotonic_s':10.2}):
  value=evidence();value['goal'].update(change)
  assert not evaluate_handoff('task-a',value,10.65)['can_release']


def test_supervisor_must_be_paused_and_observed_after_handoff():
 for change in ({'enabled':True},{'pause_acknowledged':False},{'received_monotonic_s':9.9},{'received_monotonic_s':9.0}):
  value=evidence();value['supervisor'].update(change)
  assert 'SUPERVISOR_PAUSE_UNCONFIRMED' in evaluate_handoff('task-a',value,10.65)['reasons']


def test_wheels_require_multiple_recent_continuous_zero_samples():
 for change in ('moving','stale','sparse','duplicate','pre_handoff','nonfinite'):
  value=copy.deepcopy(evidence());rows=value['wheels']
  if change=='moving':rows[-1]['velocity'][0]=.01
  if change=='stale':rows[-1]['received_monotonic_s']=9.9
  if change=='sparse':rows[1]['received_monotonic_s']=10.29
  if change=='duplicate':rows[1]['received_monotonic_s']=rows[0]['received_monotonic_s']
  if change=='pre_handoff':rows[0]['received_monotonic_s']=9.9
  if change=='nonfinite':rows[-1]['velocity'][0]=float('nan')
  assert not evaluate_handoff('task-a',value,10.65)['can_release']
