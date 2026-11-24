#!/usr/bin/env python3
"""Actual read-only ROS observer with fake inputs; no hardware or robot topics."""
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
        raise RuntimeError('isolated localhost ROS domain required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan,JointState
    from nav_msgs.msg import Odometry
    from std_msgs.msg import String
    from geometry_msgs.msg import Twist,TransformStamped
    from tf2_ros import TransformBroadcaster
    from runtime.control_observations import RuntimeControlObservations
    from runtime.control_ros_observer import RosControlObserver
    from runtime.mapping_zero import MappingZeroCollector
    from framework.authority_protocol import AuthorityError,digest
    rclpy.init(args=[])
    prefix='/test/foundation/observer'
    remaps=['--ros-args','-r','/tf:='+prefix+'/tf','-r','/tf_static:='+prefix+'/tf_static']
    producer=rclpy.create_node('fake_control_inputs',cli_args=remaps)
    observer=rclpy.create_node('control_observer_under_test',cli_args=remaps)
    executor=MultiThreadedExecutor(num_threads=2)
    for node in (producer,observer):executor.add_node(node)
    thread=threading.Thread(target=executor.spin,daemon=True)
    context=dict(robot_id='fake-robot',boot_id='fake-boot',service_generation='fake-manager',
        localization_epoch='fake-epoch',release_id='fake-release',policy_digest='fake-policy')
    store=RuntimeControlObservations(context,authority_generation='fake-authority')
    topics={k:prefix+'/'+k for k in ('scan','odom','wheels','safety','output','cmd_vel')}
    pubs={key:producer.create_publisher(kind,topics[key],qos) for key,kind,qos in (
        ('scan',LaserScan,qos_profile_sensor_data),('odom',Odometry,qos_profile_sensor_data),
        ('wheels',JointState,qos_profile_sensor_data),('safety',String,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)),
        ('output',String,1),('cmd_vel',Twist,1))}
    transform=TransformBroadcaster(producer)
    port=RosControlObserver(observer,store,localization_current=lambda:dict(context),topics=topics,
        wheel_names=('lf','lr','rf','rr'))
    binding=dict(schema_version=1,task_id='fake-task',context_digest=digest(context),source_session='fake-source',
        authority_generation='fake-authority',boot_id='fake-boot',fence=1)
    sequence=0;scan_enabled=True
    def emit():
        nonlocal sequence
        stamp=producer.get_clock().now().to_msg()
        if scan_enabled:
            msg=LaserScan();msg.header.frame_id='laser';msg.header.stamp=stamp
            msg.range_min=.1;msg.range_max=10.;msg.ranges=[2.]*12;pubs['scan'].publish(msg)
        msg=Odometry();msg.header.frame_id='odom';msg.child_frame_id='base_footprint';msg.header.stamp=stamp
        msg.pose.pose.orientation.w=1.;pubs['odom'].publish(msg)
        msg=JointState();msg.header.stamp=stamp;msg.name=['lf','lr','rf','rr'];msg.velocity=[0.]*4;pubs['wheels'].publish(msg)
        tf=TransformStamped();tf.header.stamp=stamp;tf.header.frame_id='map';tf.child_frame_id='base_footprint'
        tf.transform.rotation.w=1.;transform.sendTransform(tf)
        data=dict(status_schema_version=2,ready_error='',ready_error_code='NONE',enabled=False,motion_output=True,external_navigation=True,
            control_observation=dict(schema_version=1,session='fake-supervisor',sequence=sequence,generated_monotonic_s=time.monotonic()))
        pubs['safety'].publish(String(data=json.dumps(data)))
        info=producer.get_publishers_info_by_topic(topics['cmd_vel'])
        if len(info)==1:
            pubs['output'].publish(String(data=json.dumps(dict(schema_version=1,ready=True,authority_generation='fake-authority',
                boot_id='fake-boot',publisher_endpoint=bytes(info[0].endpoint_gid).hex(),received_monotonic_s=time.monotonic(),
                publication=dict(schema_version=1,sequence=sequence+1,generated_monotonic_s=time.monotonic(),velocity=[0.]*6)))))
        sequence+=1
    timer=producer.create_timer(.04,emit)
    report=dict(schema_version=1,scope='isolated_read_only_ros_observer_with_fake_inputs',passed=False,
        motion_submitted=False,hardware_verified=False,production_chain_replaced=False)
    thread.start()
    try:
        deadline=time.monotonic()+5;sample=None
        while time.monotonic()<deadline:
            try:sample=store.inputs(binding);break
            except AuthorityError:time.sleep(.02)
        assert sample is not None,store.snapshot()
        time.sleep(.7)
        assert store.wheel_stop(store.born)['stopped_verified'],store.snapshot()
        zero=MappingZeroCollector(store,boot_id='fake-boot',authority_generation='fake-authority',
            authority_snapshot=lambda:dict(schema_version=1,boot_id='fake-boot',authority_generation='fake-authority',
                state='IDLE',sampled_monotonic_s=time.monotonic(),revision=1,context_digest=None,source_session=None,command=None),
            producer_snapshot=lambda change:dict(schema_version=1,change_id=change,boot_id='fake-boot',
                authority_generation='fake-authority',generated_monotonic_s=time.monotonic(),quiescent=True))
        zero_receipt=zero.collect({'change_id':'fake-map-change'},since=store.born)
        assert zero_receipt['final_output_zero'] is True and zero_receipt['stopped_verified'] is True
        sample=store.inputs(binding);assert sample['input_seq']>=2
        scan_enabled=False
        time.sleep(.5)
        try:store.inputs(binding)
        except AuthorityError as exc:assert exc.code=='CONTROL_SCAN_STALE',store.snapshot()
        else:raise AssertionError('old scan freshness was extended')
        assert not observer.get_publishers_info_by_topic('/cmd_vel')
        report.update(passed=True,scan_loss_rejected=True,observer=store.snapshot(),cmd_vel_publishers=0,
            wheel_stop_observed_from_fake_feedback=True,received_before_loss=sample['input_seq'])
        report['mapping_zero_receipt_from_fake_sources']=zero_receipt
    finally:
        shutdown_complete=executor.shutdown(timeout_sec=2.);thread.join(2.)
        report['owned_executor_cleaned']=shutdown_complete is True and not thread.is_alive()
        producer.destroy_timer(timer);port.close()
        for node in (observer,producer):node.destroy_node()
        rclpy.shutdown()
        report['passed']=report['passed'] and report['owned_executor_cleaned']
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=run(args.output);print(args.output/'report.json')
    raise SystemExit(0 if value['passed'] else 1)
