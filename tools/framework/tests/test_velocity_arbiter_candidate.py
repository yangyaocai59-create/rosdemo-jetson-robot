import copy
import sys
import threading
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.velocity_arbiter_candidate import VelocityArbiterCandidate,ArbiterConflict


def setup():
 clock=[10.]
 arbiter=VelocityArbiterCandidate(linear_limit=.15,angular_limit=.4,clock=lambda:clock[0])
 token=arbiter.grant('task-a','navigation',1.,explicit_authorization=True)
 arbiter.update_gate(token,'task-a',True)
 return arbiter,token,clock


def handoff(when):
 return {'task_id':'task-a','handoff_requested_monotonic_s':when,
         'new_goals_disabled':True,'heartbeat_disabled':True,
         'goal':{'issued':False,'pending_acceptance':False},
         'supervisor':{'pause_acknowledged':True,'enabled':False,'received_monotonic_s':when+.55},
         'wheels':[{'received_monotonic_s':when+x,'velocity':[0.,0.,0.,0.]} for x in (0,.15,.30,.45,.6)],
         'executor_exited':True,'process_group_gone':True,'legacy_locks_free':True}


def test_only_explicit_owner_with_fresh_gate_can_send():
 a,token,clock=setup();a.submit(token,'navigation',1,.15,.4)
 assert a.tick()=={'linear':.15,'angular':.4,'state':'active'}
 with pytest.raises(ArbiterConflict):a.grant('task-b','teleop',1,explicit_authorization=True)
 with pytest.raises(ArbiterConflict):a.submit('wrong','navigation',2,.1,0)
 assert a.tick()['linear']==.15


@pytest.mark.parametrize('linear,angular,seq,source',[(.16,0,1,'navigation'),(0,.41,1,'navigation'),(float('nan'),0,1,'navigation'),(0,0,True,'navigation'),(0,0,1,'teleop')])
def test_invalid_command_latches_zero(linear,angular,seq,source):
 a,token,_=setup()
 with pytest.raises(ValueError):a.submit(token,source,seq,linear,angular)
 assert a.tick()=={'linear':0.,'angular':0.,'state':'draining'}


def test_replay_and_stale_data_cannot_resume_without_handoff():
 a,token,clock=setup();a.submit(token,'navigation',1,.1,0)
 with pytest.raises(ValueError):a.submit(token,'navigation',1,.1,0)
 assert a.tick()['state']=='draining'
 with pytest.raises(ArbiterConflict):a.update_gate(token,'task-a',True)
 with pytest.raises(ArbiterConflict):a.grant('task-b','teleop',1,explicit_authorization=True)
 b,t,clock=setup();b.submit(t,'navigation',1,.1,0);clock[0]+=.26
 assert b.tick()=={'linear':0.,'angular':0.,'state':'draining'}
 c,t,clock=setup();c.submit(t,'navigation',1,.1,0);clock[0]+=.31
 assert c.tick()['linear']==0. and c.state=='draining'


def test_lease_expiry_closed_gate_and_clock_regression_stop_output():
 for cause in ('expired','closed','regressed'):
  a,token,clock=setup();a.submit(token,'navigation',1,.1,0)
  if cause=='expired':clock[0]+=1.1
  if cause=='closed':a.update_gate(token,'task-a',False)
  if cause=='regressed':clock[0]-=.1
  assert a.tick()['linear']==0. and a.state=='draining'


def test_new_owner_requires_matching_full_handoff():
 a,token,clock=setup();a.submit(token,'navigation',1,.1,0);when=a.request_release(token)
 clock[0]=when+.65;valid=handoff(when)
 bad=copy.deepcopy(valid);bad['goal']['pending_acceptance']=True
 assert not a.finish_handoff(bad)['can_release'] and a.state=='draining'
 wrong=copy.deepcopy(valid);wrong['handoff_requested_monotonic_s']+=.01
 with pytest.raises(ArbiterConflict):a.finish_handoff(wrong)
 assert a.finish_handoff(valid)['can_release'] and a.state=='free'
 next_token=a.grant('task-b','teleop',1,explicit_authorization=True)
 assert next_token!=token
 with pytest.raises(ArbiterConflict):a.submit(token,'navigation',2,.1,0)
 with pytest.raises(ArbiterConflict):a.update_gate(token,'task-b',True)


def test_startup_and_restart_never_output_motion_without_explicit_grant():
 a=VelocityArbiterCandidate(linear_limit=.15,angular_limit=.4,clock=lambda:10.)
 assert a.tick()['linear']==0.
 with pytest.raises(ValueError):a.grant('x','navigation',1,explicit_authorization=False)


def test_competing_grants_have_only_one_owner():
 a=VelocityArbiterCandidate(linear_limit=.15,angular_limit=.4,clock=lambda:10.)
 barrier=threading.Barrier(3);success=[];failure=[]
 def attempt(task):
  barrier.wait()
  try:success.append(a.grant(task,'navigation',1,explicit_authorization=True))
  except ArbiterConflict as exc:failure.append(exc)
 threads=[threading.Thread(target=attempt,args=(f'task-{i}',)) for i in range(2)]
 for thread in threads:thread.start()
 barrier.wait()
 for thread in threads:thread.join(2)
 assert len(success)==len(failure)==1
