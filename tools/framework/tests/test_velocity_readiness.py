import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.readiness import velocity_input_issue
from framework.readiness import velocity_input_issue_with_discovery


def test_mapping_rejects_discovered_remote_or_other_velocity_sources():
 assert velocity_input_issue('map_room',[],[]) is None
 assert velocity_input_issue('map_room',['rosdemo_pc_keyboard_teleop'],[]) is not None
 assert velocity_input_issue('map_room',[],['unknown']) is not None


def test_navigation_requires_exactly_one_expected_velocity_guard():
 for task in ('find_bottle','find_object','resume_search','return_home'):
  assert velocity_input_issue(task,['scan_cmd_vel_guard'],[]) is None
  for names in ([],['rosdemo_pc_keyboard_teleop'],['scan_cmd_vel_guard','rosdemo_pc_keyboard_teleop'],['scan_cmd_vel_guard','scan_cmd_vel_guard']):
   assert velocity_input_issue(task,names,[]) is not None
  assert velocity_input_issue(task,['scan_cmd_vel_guard'],['unknown']) is not None


def test_transition_can_release_a_fully_exited_stack_but_not_other_publisher():
 assert velocity_input_issue('transition',[],[]) is None
 assert velocity_input_issue('transition',['scan_cmd_vel_guard'],[]) is None
 assert velocity_input_issue('transition',['rosdemo_pc_keyboard_teleop'],[]) is not None


class Endpoint:
 def __init__(self,name,gid):self.node_name=name;self.endpoint_gid=[gid]

def discovery(task,snapshots,timeout=.15):
 now=[0.0];calls=[0]
 def read():
  i=min(calls[0],len(snapshots)-1);calls[0]+=1
  return snapshots[i]
 def spin(seconds):now[0]+=seconds
 return velocity_input_issue_with_discovery(task,read,spin,timeout_s=timeout,clock=lambda:now[0]),calls[0]

def test_unresolved_guard_must_resolve_to_same_endpoint():
 unknown=Endpoint('_NODE_NAME_UNKNOWN_',1);guard=Endpoint('scan_cmd_vel_guard',1)
 issue,calls=discovery('transition',[([unknown],[]),([guard],[])])
 assert issue is None and calls==2
 issue,_=discovery('find_object',[([unknown],[]),([guard],[])])
 assert issue is None
 issue,_=discovery('transition',[([unknown],[]),([],[])])
 assert issue is not None
 issue,_=discovery('transition',[([unknown],[]),([Endpoint('scan_cmd_vel_guard',2)],[])])
 assert issue is not None

def test_unresolved_timeout_or_real_remote_never_grants_permission():
 unknown=Endpoint('_NODE_NAME_UNKNOWN_',1);guard=Endpoint('scan_cmd_vel_guard',1);remote=Endpoint('rosdemo_pc_keyboard_teleop',2)
 issue,calls=discovery('transition',[([unknown],[])])
 assert issue is not None and 2<=calls<=5
 for snapshots in ([([unknown,remote],[])],[([unknown],[]),([Endpoint('rosdemo_pc_keyboard_teleop',1)],[])],
                   [([unknown],[remote])],[([guard],[Endpoint('_NODE_NAME_UNKNOWN_',3)])]):
  assert discovery('transition',snapshots)[0] is not None
 assert discovery('map_room',[([unknown],[])])[0] is not None
 assert discovery('transition',[([],[])])[0] is None
