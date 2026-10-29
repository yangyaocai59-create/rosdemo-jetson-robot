#!/usr/bin/python3
"""Actual ROS launch adapters in isolated domain; no hardware or velocity topics."""
from pathlib import Path
import importlib.util,json,os,signal,sys
from launch import LaunchDescription,LaunchService
from launch.actions import ExecuteProcess,RegisterEventHandler,EmitEvent,TimerAction
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.events.process import SignalProcess
from launch.events import matches_action
from launch_ros.actions import Node
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.launch_safety import shutdown_on_unexpected_exit
assert os.environ['ROS_DOMAIN_ID']=='93' and os.environ['ROS_LOCALHOST_ONLY']=='1'
case=sys.argv[1];folder=Path(os.environ['ROOM_TEST_OUTPUT']);folder.mkdir(parents=True)
path=Path(__file__).resolve().parents[3]/'src/rosdemo_exploration/launch/bringup.launch.py';spec=importlib.util.spec_from_file_location('guarded_bringup',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
counts={'requested_shutdowns':0}
def tracked(callback):
 def result(event,context):
  actions=callback(event,context);counts['requested_shutdowns']+=len(actions);return actions
 return result
manager=Node(package='demo_nodes_cpp',executable='talker',name='shutdown_probe_manager',output='screen')
supervisor=Node(package='demo_nodes_cpp',executable='talker',name='shutdown_probe_supervisor',output='screen')
recorder=ExecuteProcess(cmd=[sys.executable,'-c','import time,signal,sys; signal.signal(signal.SIGINT,lambda *_:sys.exit(0)); signal.signal(signal.SIGTERM,lambda *_:sys.exit(0)); time.sleep(600)'],output='screen')
actions=[manager,supervisor,recorder,RegisterEventHandler(OnProcessExit(target_action=manager,on_exit=tracked(shutdown_on_unexpected_exit('task exited')))),RegisterEventHandler(OnProcessExit(target_action=supervisor,on_exit=tracked(module.supervisor_exit))),RegisterEventHandler(OnProcessExit(target_action=recorder,on_exit=tracked(shutdown_on_unexpected_exit('recorder exited'))))]
if case=='normal':actions.append(TimerAction(period=2.,actions=[EmitEvent(event=Shutdown(reason='operator completed session'))]))
else:actions.append(TimerAction(period=2.,actions=[EmitEvent(event=SignalProcess(signal_number=signal.SIGTERM,process_matcher=matches_action(supervisor)))]))
service=LaunchService(noninteractive=True);service.include_launch_description(LaunchDescription(actions));code=service.run()
counts.update(case=case,launch_returncode=code,no_hardware_started=True)
(folder/'result.json').write_text(json.dumps(counts,indent=2)+'\n');print(json.dumps(counts))
assert counts['requested_shutdowns']==(0 if case=='normal' else 1),counts
assert code==0,counts
