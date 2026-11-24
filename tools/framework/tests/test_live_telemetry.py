import copy
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.live_telemetry import capture,accept,project
from framework.world import snapshot


def test_capture_is_bounded_and_contains_no_sensor_payload():
 rows={'/scan':[{'elapsed_s':9.9,'ranges':[1,2,3]}],
       '/joint_states':[{'elapsed_s':9.95,'velocity':[0,0,0,0]}]}
 data=capture('task-a',rows,10.,100.,9.8)
 assert data['streams']['scan']['receive_age_s']<.11
 assert data['motion_permission'] is False
 assert 'ranges' not in str(data) and 'velocity' not in str(data)
 assert capture(None,rows,10.,100.) is None


def test_projection_ages_and_never_infers_permission_or_source_freshness(tmp_path):
 data=capture('task-a',{'/scan':[{'elapsed_s':9.9}]},10.,100.,monotonic_s=100.)
 task={'id':'task-a','state':'searching','task_live_telemetry':data}
 fresh=project(task,100.2)
 assert fresh['streams']['scan']['receipt_state']=='recent'
 assert fresh['streams']['camera']['receipt_state']=='unavailable'
 assert fresh['motion_permission'] is False
 assert project(dict(task,state='mapping'),100.2)['streams']['scan']['receipt_state']=='recent'
 assert project(task,102.)['streams']['scan']['receipt_state']=='stale'
 assert project(task,106.) is None
 assert project(task,99.) is None
 data['observed_unix_s']=-1000000 # Wall-clock changes cannot revive or age a monotonic snapshot.
 assert project(task,102.)['streams']['scan']['receipt_state']=='stale'
 assert snapshot(tmp_path,task)['task_live_telemetry'] is None # wall time differs
 for state in ('finished','interrupted',None):
  assert project(dict(task,state=state),100.2) is None
 assert project(dict(task,id='other'),100.2) is None


def test_accept_rejects_bad_identity_time_and_unbounded_data():
 data=capture('task-a',{'/scan':[{'elapsed_s':9.9}]},10.,100.,monotonic_s=100.)
 assert accept(data,'task-a',100.,now_monotonic=100.1)==data
 for change in ({'task_id':'other'},{'observed_unix_s':99.},{'motion_permission':True},
                {'schema_version':True},{'observed_monotonic_s':101.},{'streams':{'scan':{'receive_age_s':float('nan')}}},
                {'streams':{'scan':{'receive_age_s':-1}}},{'streams':{'scan':{'receive_age_s':86401}}}):
  bad=copy.deepcopy(data);bad.update(change)
  assert accept(bad,'task-a',100.,now_monotonic=100.1) is None
 data['streams']['unknown']={'private':'discard'}
 assert 'unknown' not in accept(data,'task-a',100.,now_monotonic=100.1)['streams']


def test_oversized_numeric_telemetry_fails_closed_without_breaking_world(tmp_path):
 huge=10**400
 assert capture('task-a',{},huge,100.,monotonic_s=100.) is None
 data=capture('task-a',{'/scan':[{'elapsed_s':9.9}]},10.,100.,monotonic_s=100.)
 assert accept(data,'task-a',huge,now_monotonic=100.1) is None
 bad=copy.deepcopy(data);bad['streams']['scan']['receive_age_s']=huge
 assert accept(bad,'task-a',100.,now_monotonic=100.1) is None
 task={'id':'task-a','state':'searching','task_live_telemetry':bad}
 assert project(task,100.2)['streams']['scan']['receipt_state']=='unavailable'
 assert snapshot(tmp_path,task)['task_live_telemetry'] is None
