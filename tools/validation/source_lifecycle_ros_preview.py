#!/usr/bin/env python3
"""Task-owned C++ tap and phase router, fake Nav2, pure final gate only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'))


def run(output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise RuntimeError('isolated localhost ROS domain required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from geometry_msgs.msg import Twist
    from ament_index_python.packages import get_package_prefix
    from runtime.control_velocity_source import RosTaskVelocitySource
    from framework.authority_protocol import digest
    from framework.motion_authority import MotionAuthority,FinalLeaseGate
    from framework.phase_bound_source import PhaseBoundSource
    rclpy.init(args=[])
    producer=rclpy.create_node('fake_source_lifecycle_producer');observer=rclpy.create_node('source_lifecycle_under_test')
    executor=MultiThreadedExecutor(num_threads=2)
    for node in (producer,observer):executor.add_node(node)
    thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
    raw_topic='/test/foundation/source_lifecycle/raw';guarded_topic='/test/foundation/source_lifecycle/guarded'
    raw=producer.create_publisher(Twist,raw_topic,1);guarded=producer.create_publisher(Twist,guarded_topic,1)
    binary=Path(get_package_prefix('rosdemo_navigation'))/'lib/rosdemo_navigation/velocity_source_tap'
    attestation=dict(attestation='launcher_attested',component='velocity_source_tap',executable=str(binary),
        sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    authority=MotionAuthority('fake-lifecycle-robot','fake-boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id=authority.robot_id,boot_id=authority.boot_id,service_generation='fake-manager',
        localization_epoch='fake-epoch',release_id='fake-release',policy_digest='fake-policy')
    binding=dict(schema_version=1,task_id='fake-task',context_digest=digest(context),source_session='fake-navigation-source',
        authority_generation=authority.generation,boot_id=authority.boot_id,fence=1)
    stop=threading.Event()
    source=RosTaskVelocitySource(observer,attestation,binding,stop_event=stop,raw_topic=raw_topic,guarded_topic=guarded_topic,
        sample_prefix='/test/foundation/source_lifecycle/observations')
    report=dict(schema_version=1,scope='isolated_owned_cpp_source_and_pure_final_gate',passed=False,
        motion_submitted=False,hardware_verified=False,production_chain_replaced=False,
        artifact_scope='fixture_fixed_binary_hash_only')
    try:
        source.wait_ready()
        end=time.monotonic()+3;zero=Twist()
        while time.monotonic()<end and not source.producer_zero(binding):
            raw.publish(zero);time.sleep(.01);guarded.publish(zero);time.sleep(.02)
        assert source.producer_zero(binding),source.snapshot()
        assert authority.snapshot()['state']=='IDLE' and authority.snapshot()['command'] is None
        receipt=authority.reserve('fake-task',context,readiness_verified=True,source_session=binding['source_session'])
        authority.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
        authority.activate(receipt,launch_receipt='fake-launch',producer_quiescent=True)
        router=PhaseBoundSource(authority,receipt,**source.source_endpoints(binding))
        def report_health(phase,sequence):
            return dict(task_id='fake-task',context_digest=receipt['context_digest'],source_session=binding['source_session'],
                executor_seq=sequence,ready=True,phase=phase,generated_monotonic_s=time.monotonic())
        proof=dict(task_id='fake-task',context_digest=receipt['context_digest'],source_session=binding['source_session'],
            goal_ledger_idle=True,producer_zero=True,wheels_stopped=True,received_monotonic_s=time.monotonic())
        router.observe_execution(report_health('OBSERVING',0),inputs_ready=True,quiescence=proof)
        source.bind(binding,router)
        router.observe_execution(report_health('NAVIGATING',1),inputs_ready=True)
        gate=FinalLeaseGate(authority_generation=authority.generation,boot_id=authority.boot_id)
        message=Twist();message.linear.x=.15;message.angular.z=.4
        seq=2;nonzero=0;deadline=time.monotonic()+.8
        while time.monotonic()<deadline:
            router.observe_execution(report_health('NAVIGATING',seq),inputs_ready=True)
            authority.health(receipt,seq,ready=True,context_digest=receipt['context_digest'])
            authority.renew(receipt,seq,service_generation='fake-manager');seq+=1
            raw.publish(message);time.sleep(.01);guarded.publish(message);time.sleep(.02)
            gate.receive(authority.snapshot());nonzero+=int(gate.tick()==(.15,.4))
        assert nonzero>=8,source.snapshot()
        # Cached downstream commands keep their new DDS stamps. The original
        # raw producer stops; its age must still revoke this exact task.
        deadline=time.monotonic()+.5;tail=[]
        while time.monotonic()<deadline:
            if authority.snapshot()['state']=='ACTIVE':
                router.observe_execution(report_health('NAVIGATING',seq),inputs_ready=True)
                authority.health(receipt,seq,ready=True,context_digest=receipt['context_digest'])
                authority.renew(receipt,seq,service_generation='fake-manager');seq+=1
            guarded.publish(message);time.sleep(.02)
            gate.receive(authority.snapshot());tail.append(gate.tick())
        assert authority.snapshot()['state']=='DRAINING' and tail[-1]==(0.,0.)
        assert source.tap.done.wait(3) and source.tap.group_gone is True
        assert not observer.get_publishers_info_by_topic('/cmd_vel')
        report.update(passed=True,nonzero_pure_gate_samples=nonzero,stale_raw_rejected=True,
            authority_reason=authority.snapshot()['reason_code'],source=source.snapshot(),cmd_vel_publishers=0)
    finally:
        stop.set();source.tap.done.wait(3)
        report['owned_tap_cleaned']=source.tap.group_gone is True
        executor.shutdown(timeout_sec=2.);thread.join(2.)
        report['owned_executor_cleaned']=not thread.is_alive()
        for node in (observer,producer):node.destroy_node()
        rclpy.shutdown()
        report['passed']=report['passed'] and report['owned_tap_cleaned'] and report['owned_executor_cleaned']
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=run(args.output);print(args.output/'report.json');raise SystemExit(0 if value['passed'] else 1)
