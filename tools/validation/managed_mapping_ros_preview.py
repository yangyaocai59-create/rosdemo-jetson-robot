#!/usr/bin/env python3
"""Run installed task-only mapper with no ACTIVE grant, sensors or robot stack.

Proves bootstrapping, public-start rejection and parent-channel-loss teardown.
It does not validate live mapping readiness, motion, SLAM/Nav2 or wheel stop.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def run(install,output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise ValueError('isolated localhost ROS domain required')
    import rclpy
    import yaml
    from ament_index_python.packages import get_package_prefix,get_package_share_directory
    from std_srvs.srv import Trigger
    import rosdemo_auto_mapping.managed_executor as managed
    from rosdemo_auto_mapping.navigation_identity import load_execution_health_sender
    from rosdemo_auto_mapping.session_plan import SessionOptions,build_session_plan,publish_session_plan
    install=Path(install).resolve();output=Path(output).resolve()
    if (Path(get_package_prefix('rosdemo_auto_mapping')).resolve()!=install/'rosdemo_auto_mapping'
            or not Path(managed.__file__).resolve().is_relative_to(install/'rosdemo_auto_mapping')):
        raise ValueError('mixed installed mapping executor')
    load_execution_health_sender()
    from framework.execution_health import ExecutionHealthChannel
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from tasks.mapping_process import finish_mapping_child
    output.mkdir(parents=True,exist_ok=False)
    report=dict(passed=False,scope='installed_task_only_mapper_no_activation',motion_submitted=False,
        hardware_verified=False,production_chain_replaced=False,stopped_verified=None)
    config=Path(get_package_share_directory('rosdemo_exploration'))/'config'
    room=Path(get_package_share_directory('rosdemo_auto_mapping'))/'config/room.yaml'
    folder=output/'prepared_session'
    files=build_session_plan(SessionOptions(real=True,return_to_start=True),folder=folder,
        room_config=yaml.safe_load(room.read_bytes()),
        mapper_config=yaml.safe_load((config/'mapper_exploration.yaml').read_bytes()),
        nav_config=yaml.safe_load((config/'nav2_exploration.yaml').read_bytes()))
    publish_session_plan(folder,files)
    binding=dict(kind='prepared_mapping',session_directory=str(folder),
        session_sha256=hashlib.sha256(files['session.json']).hexdigest(),mapping_session_id='isolated-prepared-session')
    channel=ExecutionHealthChannel(task_id='managed-mapping-preview',context_digest='isolated-context',
        source_session='isolated-source',require_navigation=True,execution_artifact=binding)
    process=None;node=None;clients=[];stream=None
    rclpy.init(args=[])
    try:
        node=rclpy.create_node('managed_mapping_parent_fixture')
        if node.get_publishers_info_by_topic('/cmd_vel'):raise RuntimeError('unexpected velocity publisher')
        exe=install/'rosdemo_auto_mapping/lib/rosdemo_auto_mapping/room_mapper_managed'
        stream=(output/'child.log').open('wb')
        env=dict(os.environ,ROSDEMO_TASK_ID='managed-mapping-preview',
                 ROSDEMO_EXECUTOR_HEALTH_FD=str(channel.child_descriptor))
        process=subprocess.Popen([str(exe)],env=env,pass_fds=(channel.child_descriptor,),
            start_new_session=True,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
        channel.bind(process)
        deadline=time.monotonic()+12;observed=[]
        while time.monotonic()<deadline:
            rclpy.spin_once(node,timeout_sec=.01)
            value=channel.poll()
            if value is not None:
                observed.append(value)
                if len(observed)>=3:break
        if len(observed)<3 or any(v['phase']!='INITIALIZING' or v['ready'] is not False for v in observed):
            raise RuntimeError('mapper did not remain unready without real inputs')
        for service in ('/auto_mapping/start','/auto_mapping/return_home'):
            client=node.create_client(Trigger,service);clients.append(client)
            if not client.wait_for_service(timeout_sec=3):raise RuntimeError('mapper control endpoint absent')
            future=client.call_async(Trigger.Request());deadline=time.monotonic()+3
            while not future.done() and time.monotonic()<deadline:
                rclpy.spin_once(node,timeout_sec=.01);channel.poll()
            if not future.done() or future.result().success is not False:
                raise RuntimeError('public mapping control bypassed activation')
        names=set(node.get_node_names())
        if names-{'room_mapper','managed_mapping_parent_fixture'}:
            raise RuntimeError('task-only executor launched unexpected nodes: '+repr(names))
        if node.get_publishers_info_by_topic('/cmd_vel'):raise RuntimeError('unexpected velocity publisher')
        claim=json.loads((folder/'managed_execution.json').read_text())
        if claim['execution_artifact']!=binding or claim['pid']!=process.pid:
            raise RuntimeError('session claim not bound to original child')
        channel.close()
        # EOF/backpressure is terminal. Do not send ACK or SIGINT to make the
        # assertion pass: the real child must detect the lost parent itself.
        status=process.wait(timeout=5)
        if status==0:raise RuntimeError('lost parent was reported as normal mapping completion')
        report.update(passed=True,child_exit_status=status,parent_disconnect_observed=True,
            public_start_and_return_rejected=True,observed_nodes=sorted(names),
            health_phases=sorted({v['phase'] for v in observed}),cmd_vel_publishers=0,
            activation_sent=False,loaded_executor=str(Path(managed.__file__).resolve()))
    except Exception as exc:report['error']=type(exc).__name__+': '+str(exc)
    finally:
        channel.close()
        cleanup=finish_mapping_child(process,interrupt_timeout_s=2,terminate_timeout_s=2)
        report['cleanup']=cleanup
        report['passed']=report['passed'] and cleanup['cleanup_verified'] is True
        if stream is not None:stream.close()
        if node is not None:
            for client in clients:node.destroy_client(client)
            node.destroy_node()
        rclpy.try_shutdown()
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();value=run(args.install,args.output)
    print(args.output/'report.json');raise SystemExit(0 if value['passed'] else 1)
