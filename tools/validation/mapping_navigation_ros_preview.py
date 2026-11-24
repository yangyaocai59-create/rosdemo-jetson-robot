#!/usr/bin/env python3
"""Installed mapping identity transport, fake namespaced Nav2 action only."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
import uuid


def run(install,output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise ValueError('isolated localhost ROS domain required')
    from ament_index_python.packages import get_package_prefix
    import rclpy
    from rclpy.action import ActionClient,ActionServer,GoalResponse,CancelResponse
    from rclpy.callback_groups import ReentrantCallbackGroup
    from rclpy.executors import MultiThreadedExecutor
    from nav2_msgs.action import NavigateToPose
    from unique_identifier_msgs.msg import UUID
    import rosdemo_auto_mapping.navigation_identity as identity
    from rosdemo_auto_mapping.node import _goal_bytes
    install=Path(install).resolve()
    if (Path(get_package_prefix('rosdemo_auto_mapping')).resolve()!=install/'rosdemo_auto_mapping'
            or not Path(identity.__file__).resolve().is_relative_to(install/'rosdemo_auto_mapping')):
        raise ValueError('mixed mapping package overlay')
    Transport=identity.load_navigation_transport_type()
    project=identity.load_mapping_execution_projector()
    core=install/'rosdemo_auto_mapping/share/rosdemo_auto_mapping/core'
    module_paths={name:str(Path(sys.modules[name].__file__).resolve()) for name in identity.CORE_MODULES}
    if any(not Path(value).is_relative_to(core) for value in module_paths.values()):
        raise ValueError('mixed installed navigation identity helpers')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    report=dict(schema_version=1,passed=False,scope='isolated_installed_mapping_transport_fake_nav2_action',
        motion_submitted=False,hardware_verified=False,production_chain_replaced=False,
        loaded_memory_code_verified=False,module_paths=module_paths)
    rclpy.init(args=[]);server_node=rclpy.create_node('fake_mapping_navigator');client_node=rclpy.create_node('mapping_identity_probe')
    executor=MultiThreadedExecutor(num_threads=4)
    executor.add_node(server_node);executor.add_node(client_node)
    errors=[];seen=[];server=None;transport=None
    def spin():
        try:executor.spin()
        except BaseException as exc:errors.append(type(exc).__name__)
    thread=threading.Thread(target=spin,daemon=True)
    def execute(handle):
        seen.append(bytes(handle.goal_id.uuid).hex())
        # First goal succeeds, second is intentionally cancellable. All action
        # endpoints remain under /test/foundation; no velocity publisher exists.
        if len(seen)==1:handle.succeed();return NavigateToPose.Result()
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if handle.is_cancel_requested:handle.canceled();return NavigateToPose.Result()
            time.sleep(.01)
        handle.abort();return NavigateToPose.Result()
    def done(future,seconds=5):
        deadline=time.monotonic()+seconds
        while not future.done() and time.monotonic()<deadline:time.sleep(.01)
        if not future.done():raise RuntimeError('fake mapping action deadline')
        return future.result()
    try:
        if client_node.get_publishers_info_by_topic('/cmd_vel'):raise RuntimeError('real velocity publisher in test domain')
        server=ActionServer(server_node,NavigateToPose,'/test/foundation/mapping/navigate',execute,
            goal_callback=lambda _:GoalResponse.ACCEPT,cancel_callback=lambda _:CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())
        raw=ActionClient(client_node,NavigateToPose,'/test/foundation/mapping/navigate')
        transport=Transport(raw,task_id='mapping-action-fixture',
            make_goal_id=lambda:UUID(uuid=list(uuid.uuid4().bytes)),goal_bytes=_goal_bytes)
        initial=project('PAUSED',task_id='mapping-action-fixture',navigation=transport.control_observation(),
                        ready=True,activated=False)
        if initial['phase']!='READY_PAUSED':raise RuntimeError('initial mapper ledger not paused')
        thread.start()
        if not transport.wait_for_server(timeout_sec=3) or not transport.server_is_ready():raise RuntimeError('fake server unavailable')
        goal=NavigateToPose.Goal();goal.pose.header.frame_id='map';goal.pose.pose.orientation.w=1.
        first=done(transport.send_goal_async(goal));first_result=done(first.get_result_async())
        if first_result.status!=4:raise RuntimeError('fake navigation did not succeed')
        second=done(transport.send_goal_async(goal));done(second.cancel_goal_async())
        before=transport.report()['current']
        if before['terminal_status'] is not None:raise RuntimeError('cancel acknowledgement became terminal evidence')
        pending=project('STOPPING',task_id='mapping-action-fixture',navigation=transport.control_observation(),
                        ready=True,activated=True,after_save='return',stop_cause='PARTIAL')
        if pending['phase']!='QUIESCING':raise RuntimeError('checkpoint cancellation not zero-only')
        second_result=done(second.get_result_async());final=transport.report()
        if second_result.status!=5 or final['current']['terminal_status']!=5:raise RuntimeError('fake cancellation terminal mismatch')
        if len(seen)!=2 or seen[0]==seen[1] or seen[-1]!=final['current']['identity'][2]:raise RuntimeError('actual goal UUID mismatch')
        if client_node.get_publishers_info_by_topic('/cmd_vel'):raise RuntimeError('unexpected real velocity publisher')
        saved=project('SAVING',task_id='mapping-action-fixture',navigation=transport.control_observation(),
                      ready=True,activated=True,after_save='return')
        terminal=project('DONE',task_id='mapping-action-fixture',navigation=transport.control_observation(),
                         ready=False,activated=True)
        if saved['phase']!='OBSERVING' or terminal['phase']!='FINALIZING':
            raise RuntimeError('checkpoint and task finalization conflated')
        report.update(passed=True,actual_goal_ids=seen,cancel_ack_not_terminal=True,
                      navigation_identity=final,cmd_vel_publishers=0,stopped_verified=None,
                      fake_action_goals_sent=2,
                      mapping_health_phases=[initial['phase'],pending['phase'],saved['phase'],terminal['phase']])
    except Exception as exc:report['error']=type(exc).__name__+': '+str(exc)
    finally:
        shutdown=executor.shutdown(timeout_sec=4)
        if thread.ident is not None:thread.join(2)
        report['executor_errors']=list(errors)
        report['owned_executor_cleaned']=shutdown is True and not thread.is_alive() and not errors
        if transport:transport.destroy()
        if server:server.destroy()
        for node in (client_node,server_node):node.destroy_node()
        rclpy.try_shutdown()
        report['passed']=report['passed'] and report['owned_executor_cleaned']
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--install',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=run(args.install,args.output);print(args.output/'report.json');raise SystemExit(0 if value['passed'] else 1)
