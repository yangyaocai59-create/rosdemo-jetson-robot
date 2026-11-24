"""Conservative candidate evaluation for a cooperating owner's handoff.

Inputs are evidence supplied by trusted adapters, not a hardware safety layer.
This does not control ROS, inspect the graph, or release the ownership lock.
"""
import math


def _number(value):return type(value) in (int,float) and math.isfinite(value)


def evaluate_handoff(task_id,evidence,now):
 reasons=[]
 if not isinstance(task_id,str) or not task_id or not isinstance(evidence,dict) or not _number(now):
  raise ValueError('invalid handoff input')
 if evidence.get('task_id')!=task_id:reasons.append('TASK_ID_MISMATCH')
 requested=evidence.get('handoff_requested_monotonic_s')
 if not _number(requested) or not 0<=requested<=now:
  reasons.append('HANDOFF_TIME_INVALID');requested=now
 if evidence.get('new_goals_disabled') is not True:reasons.append('NEW_GOALS_NOT_DISABLED')
 if evidence.get('heartbeat_disabled') is not True:reasons.append('HEARTBEAT_NOT_DISABLED')
 goal=evidence.get('goal')
 if not isinstance(goal,dict):reasons.append('GOAL_STATE_UNKNOWN')
 else:
  if goal.get('pending_acceptance') is not False:reasons.append('GOAL_ACCEPTANCE_PENDING')
  issued=goal.get('issued')
  if issued is True:
   goal_id=goal.get('id');status=goal.get('terminal_status');stamp=goal.get('terminal_received_monotonic_s')
   issued_at=goal.get('issued_monotonic_s')
   if (not isinstance(goal_id,str) or not goal_id or type(status) is not int or status not in (4,5,6)
       or not _number(issued_at) or not _number(stamp) or not 0<=issued_at<=stamp<=now or issued_at>requested):
    reasons.append('GOAL_TERMINAL_UNCONFIRMED')
  elif issued is not False:reasons.append('GOAL_STATE_UNKNOWN')
 supervisor=evidence.get('supervisor')
 if not isinstance(supervisor,dict):reasons.append('SUPERVISOR_UNKNOWN')
 else:
  stamp=supervisor.get('received_monotonic_s')
  if (supervisor.get('pause_acknowledged') is not True or supervisor.get('enabled') is not False
      or not _number(stamp) or not requested<=stamp<=now or now-stamp>1.):reasons.append('SUPERVISOR_PAUSE_UNCONFIRMED')
 wheels=evidence.get('wheels')
 if not isinstance(wheels,list) or not 4<=len(wheels)<=1000:
  reasons.append('WHEEL_EVIDENCE_INSUFFICIENT')
 else:
  stamps=[];valid=True
  for sample in wheels:
   if not isinstance(sample,dict):valid=False;break
   stamp=sample.get('received_monotonic_s');velocity=sample.get('velocity')
   if (not _number(stamp) or not requested<=stamp<=now or not isinstance(velocity,(list,tuple))
       or len(velocity)!=4 or any(not _number(v) or abs(v)>1e-6 for v in velocity)):
    valid=False;break
   stamps.append(stamp)
  if (not valid or stamps!=sorted(set(stamps)) or not stamps or stamps[-1]-stamps[0]<.5
      or now-stamps[-1]>.5 or any(b-a>.2 for a,b in zip(stamps,stamps[1:]))):
   reasons.append('WHEEL_STOP_UNCONFIRMED')
 if evidence.get('executor_exited') is not True:reasons.append('EXECUTOR_STILL_RUNNING_OR_UNKNOWN')
 if evidence.get('process_group_gone') is not True:reasons.append('PROCESS_GROUP_STILL_RUNNING_OR_UNKNOWN')
 if evidence.get('legacy_locks_free') is not True:reasons.append('LEGACY_LOCKS_NOT_CONFIRMED_FREE')
 return {'schema_version':1,'task_id':task_id,'can_release':not reasons,'reasons':reasons,
         'scope':'trusted_cooperating_owner_only','all_remote_sources_absent_proven':False,
         'motion_submitted':False}
