#!/usr/bin/env python3
"""Real DDS source identity/time with fake Nav2 commands; no robot outputs."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
import signal
import subprocess

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'))


def run(output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise RuntimeError('isolated localhost ROS domain required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from geometry_msgs.msg import Twist
    from ament_index_python.packages import get_package_prefix
    from framework.motion_authority import MotionAuthority,FinalLeaseGate
    from framework.navigation_ingress import NavigationIngress
    from rosdemo_motion_guard.source_adapter import RosNavigationSource,publisher_identity
    rclpy.init()
    producer=rclpy.create_node('fake_navigation_source')
    adapter=rclpy.create_node('foundation_navigation_source_test')
    executor=MultiThreadedExecutor(num_threads=2)
    for node in (producer,adapter):executor.add_node(node)
    thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
    raw_topic='/test/foundation/navigation/raw';guard_topic='/test/foundation/navigation/scan_guarded'
    raw=producer.create_publisher(Twist,raw_topic,1);guarded=producer.create_publisher(Twist,guard_topic,1)
    sample_topic='/test/foundation/navigation/source_samples'
    tap=Path(get_package_prefix('rosdemo_navigation'))/'lib/rosdemo_navigation/velocity_source_tap'
    log=(output/'tap.log').open('w')
    child=subprocess.Popen([str(tap),'--ros-args','-p','source_session:=fake-navigation-session',
        '-p','tap_instance_id:=fake-tap','-p','raw_topic:='+raw_topic,'-p','guarded_topic:='+guard_topic,
        '-p','sample_topic:='+sample_topic],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    deadline=time.monotonic()+3
    while time.monotonic()<deadline and not adapter.count_publishers(sample_topic):time.sleep(.01)
    if child.poll() is not None or not adapter.count_publishers(sample_topic):
        child.terminate();child.wait(timeout=2);log.close()
        executor.shutdown(timeout_sec=2.);thread.join(2.)
        for node in (adapter,producer):node.destroy_node()
        rclpy.shutdown()
        raise RuntimeError('metadata tap did not start; see tap.log')
    authority=MotionAuthority('test-source-robot','fake-boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='test-source-robot',boot_id='fake-boot',service_generation='fake-manager',
                 localization_epoch='fake-epoch',release_id='fake-release',policy_digest='fake-policy')
    receipt=authority.reserve('fake-task',context,readiness_verified=True,source_session='fake-navigation-session')
    authority.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
    authority.activate(receipt,launch_receipt='fake-launch',producer_quiescent=True)
    def endpoint(topic):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            info=adapter.get_publishers_info_by_topic(topic)
            if len(info)==1:return publisher_identity(info[0].endpoint_gid)
            time.sleep(.01)
        raise RuntimeError('test publisher discovery failed')
    ingress=NavigationIngress(receipt,raw_endpoint=endpoint(raw_topic),guarded_endpoint=endpoint(guard_topic),
        submit=lambda owner,cmd:authority.submit(owner,cmd['sequence'],**{k:v for k,v in cmd.items() if k!='sequence'}),
        revoke=authority.revoke,producer_quiescent=True,activated=True)
    source=RosNavigationSource(adapter,ingress,sample_topic=sample_topic,tap_instance_id='fake-tap')
    gate=FinalLeaseGate(authority_generation=authority.generation,boot_id=authority.boot_id)
    report=dict(schema_version=1,scope='isolated_dds_sources_and_pure_final_gate',passed=False,
                motion_submitted=False,hardware_verified=False,production_chain_replaced=False)
    nonzero=0;sequence=1
    try:
        deadline=time.monotonic()+3
        while (raw.get_subscription_count()!=1 or guarded.get_subscription_count()!=1) and time.monotonic()<deadline:
            authority.health(receipt,sequence,ready=True,context_digest=receipt['context_digest'])
            receipt=authority.renew(receipt,sequence,service_generation='fake-manager');sequence+=1
            time.sleep(.02)
        assert raw.get_subscription_count()==guarded.get_subscription_count()==1
        message=Twist();message.linear.x=.15;message.angular.z=.4
        started=time.monotonic()
        while time.monotonic()-started<1.:
            raw.publish(message);time.sleep(.01);guarded.publish(message);time.sleep(.02)
            authority.health(receipt,sequence,ready=True,context_digest=receipt['context_digest'])
            receipt=authority.renew(receipt,sequence,service_generation='fake-manager');sequence+=1
            gate.receive(authority.snapshot())
            nonzero+=int(gate.tick()==(.15,.4))
        assert nonzero>=10,ingress.snapshot()
        # Smoother/scan output continues with NEW DDS stamps while raw stops.
        # It must not refresh the original raw-generation time.
        stale_started=time.monotonic();tail=[]
        while time.monotonic()-stale_started<.5:
            guarded.publish(message);time.sleep(.02)
            if authority.snapshot()['state']=='ACTIVE':
                authority.health(receipt,sequence,ready=True,context_digest=receipt['context_digest'])
                receipt=authority.renew(receipt,sequence,service_generation='fake-manager');sequence+=1
            gate.receive(authority.snapshot());value=gate.tick()
            if time.monotonic()-stale_started>.25:tail.append(value)
        assert tail and all(value==(0.,0.) for value in tail)
        assert authority.snapshot()['state']=='DRAINING' and not ingress.snapshot()['valid']
        assert not adapter.get_publishers_info_by_topic('/cmd_vel')
        report.update(passed=True,nonzero_test_samples=nonzero,zero_after_stale_samples=len(tail),
                      authority_reason=authority.snapshot()['reason_code'],source=ingress.snapshot(),cmd_vel_publishers=0)
    finally:
        source.close();executor.shutdown(timeout_sec=2.);thread.join(2.)
        child.send_signal(signal.SIGINT)
        try:child.wait(timeout=3.)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:child.wait(timeout=1.)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=1.)
        log.close()
        report['owned_tap_cleaned']=child.poll() is not None
        report['owned_executor_cleaned']=not thread.is_alive()
        for node in (adapter,producer):node.destroy_node()
        rclpy.shutdown()
        report['passed']=report['passed'] and report['owned_executor_cleaned'] and report['owned_tap_cleaned']
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=run(args.output)
    print(args.output/'report.json');raise SystemExit(0 if value['passed'] else 1)
