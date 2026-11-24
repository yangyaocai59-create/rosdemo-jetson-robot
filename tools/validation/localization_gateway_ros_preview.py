#!/usr/bin/env python3
"""Real ROS transport, fake localization backend, localhost-only test domain."""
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
        raise RuntimeError('explicit isolated ROS domain and localhost required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from geometry_msgs.msg import PoseWithCovarianceStamped
    from std_srvs.srv import Empty
    from slam_toolbox.srv import DeserializePoseGraph,Pause
    from framework.localization_epoch import LocalizationContextAuthority
    from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator
    from rosdemo_localization_context.ros_adapter import NativeLocalizationPort,ControlledLocalizationIngress
    prefix='/test/foundation/localization'
    rclpy.init()
    backend=rclpy.create_node('fake_foundation_localization')
    adapter=rclpy.create_node('foundation_localization_adapter')
    client=rclpy.create_node('foundation_localization_test_client')
    executor=MultiThreadedExecutor(num_threads=4)
    for node in (backend,adapter,client):executor.add_node(node)
    effects=[];rows=[];ingress=None;thread=None
    context=LocalizationContextAuthority('fake-boot',revoke=lambda _:effects.append('revoke'))
    def check_native(kind):
        assert context.current()['state'] in ('APPLYING','VERIFYING')
        effects.append('native:'+kind)
    sub=backend.create_subscription(PoseWithCovarianceStamped,prefix+'/native/initial_pose',
                                   lambda msg:check_native('initial_pose'),1)
    def reset(req,resp):check_native('reset');return resp
    def load(req,resp):
        assert req.filename==prefix+'/fake_map' and req.match_type==req.LOCALIZE_AT_POSE
        check_native('load_map');return resp
    def pause(req,resp):check_native('pause_measurements');resp.status=True;return resp
    services=[backend.create_service(typ,prefix+'/native/'+name,cb) for typ,name,cb in (
        (Empty,'reset',reset),(DeserializePoseGraph,'load_map',load),(Pause,'pause_measurements',pause))]
    def resolve(reference):
        if reference!='fake-map':raise ValueError('unknown test map')
        return prefix+'/fake_map'
    port=NativeLocalizationPort(adapter,private_prefix=prefix+'/native',resolve_map=resolve)
    def stop(ticket):
        assert context.current()['state']=='WAITING_STOP'
        effects.append('stop')
        return dict(stopped_verified=True,producer_quiescent=True)
    coordinator=LocalizationChangeCoordinator(context,stop_evidence=stop,apply_native=port.apply)
    def resolve_request(filename):
        if filename!=prefix+'/fake_map':raise ValueError('unknown test filename')
        return 'fake-map'
    report=dict(schema_version=1,scope='isolated_ros_fake_localization',motion_submitted=False,
                hardware_verified=False,production_chain_replaced=False,passed=False)
    def wait(predicate,seconds=5):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.01)
        raise RuntimeError('isolated localization transport deadline exceeded')
    def confirm():
        wait(lambda:len(rows)>0 and rows[-1]['state']=='VERIFYING')
        row=rows[-1]
        assert context.current()['state']=='VERIFYING'
        final=coordinator.confirm(row['request_id'],row['ticket']['change_id'],
            map_bundle_digest='fake-map-digest',publisher_session={'gid':'fake-publisher'},
            tf_fresh=True,alignment_confirmed=True)
        assert not final['context']['load_ack_verified']
        return final
    try:
        ingress=ControlledLocalizationIngress(adapter,coordinator,resolve_map_request=resolve_request,
                                              report=rows.append,public_prefix=prefix)
        thread=threading.Thread(target=executor.spin,daemon=True);thread.start()
        publisher=client.create_publisher(PoseWithCovarianceStamped,prefix+'/initialpose',1)
        wait(lambda:publisher.get_subscription_count()==1)
        pose=PoseWithCovarianceStamped();pose.header.frame_id='map';pose.pose.pose.orientation.w=1.
        pose.pose.pose.position.x=1.
        publisher.publish(pose)
        wait(lambda:'native:initial_pose' in effects)
        finals=[confirm()]
        for typ,name in ((Empty,'clear_localization_buffer'),(DeserializePoseGraph,'deserialize_map'),
                         (Pause,'pause_new_measurements')):
            rpc=client.create_client(typ,prefix+'/slam_toolbox/'+name)
            assert rpc.wait_for_service(timeout_sec=3.)
            req=typ.Request()
            if typ is DeserializePoseGraph:
                req.filename=prefix+'/fake_map';req.match_type=req.LOCALIZE_AT_POSE
            future=rpc.call_async(req)
            wait(future.done)
            assert future.result() is not None
            finals.append(confirm())
            client.destroy_client(rpc)
        assert context.current()['epoch_seq']==4
        assert len({row['context']['context_id'] for row in finals})==4
        assert effects==[item for op in ('initial_pose','reset','load_map','pause_measurements')
                        for item in ('revoke','stop','native:'+op)]
        assert not client.get_publishers_info_by_topic('/cmd_vel')
        report.update(passed=True,effects=effects,verified_contexts=4,cmd_vel_publishers=0)
    finally:
        report['ingress_worker_cleaned']=ingress.close() if ingress else True
        executor.shutdown(timeout_sec=2.)
        if thread:thread.join(2.)
        report['executor_cleaned']=not(thread and thread.is_alive())
        for node in (client,adapter,backend):node.destroy_node()
        rclpy.shutdown()
        report['passed']=report['passed'] and report['ingress_worker_cleaned'] and report['executor_cleaned']
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
    args=p.parse_args();result=run(args.output)
    print(args.output/'report.json');raise SystemExit(0 if result['passed'] else 1)
