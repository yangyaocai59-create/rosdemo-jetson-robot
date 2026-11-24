#!/usr/bin/env python3
"""Real ROS read-only calls against fake Nav2 services in a localhost domain.

No Nav2 launch, hardware, navigation goals or final command publisher. Fake
publisher endpoints exist for graph inspection but never send a velocity.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))


def run(output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise ValueError('isolated localhost ROS domain required')
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.parameter import Parameter
    from lifecycle_msgs.srv import GetState
    from std_srvs.srv import Trigger
    from geometry_msgs.msg import Twist
    from framework.authority_protocol import AuthorityError
    from runtime.navigation_observer import NODES, RosNavigationProbe, expected_parameters
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    expected=expected_parameters((ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes(),'/fake/installed')
    report=dict(schema_version=1,scope='real_ROS_observer_fake_navigation_services',passed=False,
        hardware_verified=False,nav2_stack_verified=False,motion_submitted=False,final_output_owned=False)
    rclpy.init(args=[])
    executor=MultiThreadedExecutor(num_threads=4);nodes={};thread=None;probe=None
    try:
        for key,params in expected.items():
            namespace,name=key.rsplit('/',1) if '/' in key else ('',key)
            node=rclpy.create_node(name,namespace='/'+namespace,enable_rosout=False)
            nodes[key]=node;executor.add_node(node)
            for param,value in params.items():
                if node.has_parameter(param):
                    assert all(r.successful for r in node.set_parameters([Parameter(param,value=value)]))
                else:node.declare_parameter(param,value)
            if key in NODES:
                def get_state(request,response):response.current_state.id=3;return response
                node.create_service(GetState,'/'+key+'/get_state',get_state)
        def ready(request,response):response.success=True;return response
        nodes['nav2_startup_guard'].create_service(Trigger,'/navigation/startup_ready',ready)
        raw=nodes['controller_server'].create_publisher(Twist,'/navigation/cmd_vel_raw',1)
        guard=nodes['scan_cmd_vel_guard'].create_publisher(Twist,'/navigation/cmd_vel_scan_guarded',1)
        observer=rclpy.create_node('navigation_read_only_observer_under_test',enable_rosout=False)
        nodes['observer']=observer;executor.add_node(observer)
        probe=RosNavigationProbe(observer,expected)
        thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
        deadline=time.monotonic()+12.;value=None
        while time.monotonic()<deadline:
            value=probe('fake-session',os.getpid())
            if value is not None:break
            time.sleep(.05)
        assert value is not None,'read-only discovery/readback did not become ready'
        assert value['parameter_values']==expected and not observer.get_publishers_info_by_topic('/cmd_vel')
        report.update(initial_readback=True,checked_nodes=len(expected),
                      checked_parameters=sum(len(v) for v in expected.values()),source_endpoints=value['source_endpoints'])
        # Change the actual ROS parameter service state, not the expected dict.
        assert nodes['controller_server'].set_parameters([
            Parameter('FollowPath.desired_linear_vel',value=.9)])[0].successful
        deadline=time.monotonic()+3.;rejected=False
        while time.monotonic()<deadline:
            try:result=probe('fake-session',os.getpid())
            except AuthorityError as exc:
                assert exc.code=='NAVIGATION_PARAMETER_MISMATCH'
                rejected=True;break
            assert result is None,'changed running parameter was accepted'
        assert rejected
        report['actual_parameter_change_rejected']=True
        assert nodes['controller_server'].set_parameters([
            Parameter('FollowPath.desired_linear_vel',value=.15)])[0].successful
        # Duplicate publisher must not be mistaken for the original controller.
        duplicate=observer.create_publisher(Twist,'/navigation/cmd_vel_raw',1)
        deadline=time.monotonic()+3.
        while time.monotonic()<deadline and len(observer.get_publishers_info_by_topic('/navigation/cmd_vel_raw'))<2:
            time.sleep(.01)
        try:probe('fake-session',os.getpid())
        except AuthorityError as exc:assert exc.code=='NAVIGATION_DUPLICATE_PUBLISHER'
        else:raise AssertionError('duplicate publisher accepted')
        observer.destroy_publisher(duplicate)
        report.update(duplicate_source_rejected=True,cmd_vel_publishers=0,passed=True)
    finally:
        cleaned=executor.shutdown(timeout_sec=3.)
        if thread is not None:thread.join(3.)
        report['owned_executor_cleaned']=cleaned is True and (thread is None or not thread.is_alive())
        try:
            if probe is not None:probe.close()
        finally:
            for node in reversed(list(nodes.values())):node.destroy_node()
            rclpy.try_shutdown()
            report['passed']=report['passed'] and report['owned_executor_cleaned']
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',required=True)
    args=parser.parse_args();result=run(args.output)
    print(json.dumps(result,indent=2));raise SystemExit(0 if result['passed'] else 1)
