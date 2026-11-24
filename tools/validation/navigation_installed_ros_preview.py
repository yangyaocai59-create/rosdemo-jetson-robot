#!/usr/bin/env python3
"""Installed source-only Nav2 with synthetic map/scan/TF; no goals or devices."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))


def run(install,output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise ValueError('isolated localhost ROS domain required')
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
    from geometry_msgs.msg import TransformStamped,Twist
    from nav_msgs.msg import OccupancyGrid,Odometry
    from sensor_msgs.msg import LaserScan
    from tf2_ros import TransformBroadcaster,StaticTransformBroadcaster
    from ament_index_python.packages import get_package_prefix
    from runtime.navigation_observer import RosNavigationProbe,expected_parameters
    from runtime.navigation_session import LAUNCH,PROFILE,MARKER,CAPABILITY,session_environment
    from tasks.mapping_process import finish_mapping_child
    install=Path(install).resolve();output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    if Path(get_package_prefix('rosdemo_navigation'))!=install/'rosdemo_navigation':
        raise ValueError('candidate install overlay not selected')
    assert json.loads((install/MARKER).read_text())==CAPABILITY
    launch_env=session_environment({key:os.environ[key] for key in
        ('HOME','USER','LANG','ROS_DOMAIN_ID','ROS_LOCALHOST_ONLY','RMW_IMPLEMENTATION') if key in os.environ},
        dict(install_prefix=str(install),expected_packages=['rosdemo_task_interfaces','rosdemo_motion_guard',
            'rosdemo_navigation','rosdemo_localization_context','rosdemo_mapping','rosdemo_exploration','rosdemo_auto_mapping']))
    data=(install/'rosdemo_exploration/share/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes()
    params=output/'nav2.yaml';params.write_bytes(data)
    expected=expected_parameters(data,install)
    report=dict(schema_version=1,passed=False,scope='installed_source_only_Nav2_synthetic_inputs',
        motion_submitted=False,hardware_verified=False,full_runtime_assembly_verified=False)
    rclpy.init(args=[])
    node=rclpy.create_node('synthetic_inputs_for_nav2_preview')
    observer=rclpy.create_node('installed_navigation_observer')
    executor=MultiThreadedExecutor(num_threads=2)
    for item in (node,observer):executor.add_node(item)
    thread=threading.Thread(target=executor.spin,daemon=True)
    process=None;probe=None;log=None
    latched=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
    map_pub=node.create_publisher(OccupancyGrid,'/map',latched)
    scan_pub=node.create_publisher(LaserScan,'/scan',qos_profile_sensor_data)
    odom_pub=node.create_publisher(Odometry,'/odom',10)
    tf=TransformBroadcaster(node);static=StaticTransformBroadcaster(node)
    base_to_laser=TransformStamped();base_to_laser.header.frame_id='base_footprint';base_to_laser.child_frame_id='laser'
    base_to_laser.transform.rotation.w=1.;base_to_laser.transform.translation.z=.2
    static.sendTransform(base_to_laser)
    grid=OccupancyGrid();grid.header.frame_id='map';grid.info.resolution=.05
    grid.info.width=200;grid.info.height=200;grid.info.origin.position.x=-5.;grid.info.origin.position.y=-5.
    grid.info.origin.orientation.w=1.;grid.data=[0]*40000
    sequence=[0];guarded=[]
    def receive(msg):
        guarded.append([getattr(v,k) for v in (msg.linear,msg.angular) for k in ('x','y','z')])
        if len(guarded)>20:del guarded[0]
    observer.create_subscription(Twist,'/navigation/cmd_vel_scan_guarded',receive,10)
    def emit():
        stamp=node.get_clock().now().to_msg();transforms=[]
        for parent,child in (('map','odom'),('odom','base_footprint')):
            item=TransformStamped();item.header.stamp=stamp;item.header.frame_id=parent;item.child_frame_id=child
            item.transform.rotation.w=1.;transforms.append(item)
        tf.sendTransform(transforms)
        odom=Odometry();odom.header.stamp=stamp;odom.header.frame_id='odom';odom.child_frame_id='base_footprint'
        odom.pose.pose.orientation.w=1.;odom_pub.publish(odom)
        scan=LaserScan();scan.header.stamp=stamp;scan.header.frame_id='laser'
        scan.angle_min=-math.pi;scan.angle_increment=2*math.pi/360;scan.angle_max=scan.angle_min+359*scan.angle_increment
        scan.range_min=.05;scan.range_max=10.;scan.scan_time=.05;scan.ranges=[2.]*360;scan_pub.publish(scan)
        if sequence[0]%10==0:grid.header.stamp=stamp;map_pub.publish(grid)
        sequence[0]+=1
    timer=node.create_timer(.05,emit)
    try:
        thread.start();probe=RosNavigationProbe(observer,expected)
        log=(output/'navigation.log').open('xb')
        argv=['/usr/bin/python3','-s','/opt/ros/humble/bin/ros2','launch',str(install/LAUNCH),
            'control_backend:=lease_source_v1','enable_motion:=false','params_file:='+str(params),
            'dds_profile:='+str(install/PROFILE)]
        process=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            close_fds=True,start_new_session=True,env=launch_env,cwd=install)
        deadline=time.monotonic()+40.;value=None
        while time.monotonic()<deadline:
            assert process.poll() is None,'installed navigation launch exited'
            assert not observer.get_publishers_info_by_topic('/cmd_vel'),'unexpected final output publisher'
            value=probe('installed-preview',process.pid)
            if value is not None:break
            time.sleep(.05)
        assert value is not None,'installed navigation did not become ready'
        assert guarded and all(all(x==0. for x in row) for row in guarded),'source output not isolated zero'
        report.update(passed=True,actual_lifecycle_states=value['lifecycle_states'],
            checked_nodes=len(expected),checked_parameters=sum(len(v) for v in expected.values()),
            observed_parameter_values=value['parameter_values'],source_endpoints=value['source_endpoints'],
            cmd_vel_publishers=0,synthetic_input_cycles=sequence[0],navigation_process_id=process.pid)
    except Exception as exc:
        report.update(error=type(exc).__name__+': '+str(exc),parameter=getattr(exc,'parameter',None))
    finally:
        cleanup=dict(finish_mapping_child(process),scope='registered_navigation_launch_group_only')
        report['process_cleanup']=cleanup
        done=executor.shutdown(timeout_sec=3.)
        if thread.ident is not None:thread.join(3.)
        report['owned_executor_cleaned']=done is True and not thread.is_alive()
        try:
            if probe is not None:probe.close()
        finally:
            node.destroy_timer(timer)
            for item in (observer,node):item.destroy_node()
            rclpy.try_shutdown()
            if log is not None:log.close()
            report['passed']=report['passed'] and cleanup['cleanup_verified'] and report['owned_executor_cleaned']
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install',required=True);parser.add_argument('--output',required=True)
    a=parser.parse_args();result=run(a.install,a.output)
    print(json.dumps({k:v for k,v in result.items() if k!='observed_parameter_values'},indent=2))
    raise SystemExit(0 if result['passed'] else 1)
