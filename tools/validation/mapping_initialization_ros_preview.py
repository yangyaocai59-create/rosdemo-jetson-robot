#!/usr/bin/env python3
"""Native map/TF transport with fake SLAM and zero facts; no robot or goals."""
import argparse
import copy
import json
import math
import os
import subprocess
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))


def run(output,install):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or os.environ.get('ROS_DOMAIN_ID')!='146':
        raise RuntimeError('fixed isolated localhost domain 146 required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.qos import QoSProfile,DurabilityPolicy,ReliabilityPolicy
    from nav_msgs.msg import OccupancyGrid
    from geometry_msgs.msg import TransformStamped
    from tf2_msgs.msg import TFMessage
    from ament_index_python.packages import get_package_prefix
    from framework.authority_protocol import AuthorityError
    from framework.localization_epoch import LocalizationContextAuthority
    from runtime.mapping_observations import RosMappingBootstrapObserver
    from runtime.mapping_preparation import MappingPreparationOwner
    from runtime.manager import Runtime
    from rosdemo_localization_context import coordinator as installed
    expected=Path(install).resolve()/'rosdemo_localization_context'
    if (Path(get_package_prefix('rosdemo_localization_context')).resolve()!=expected
            or not Path(installed.__file__).resolve().is_relative_to(expected)):
        raise RuntimeError('new candidate installed coordinator required')
    report=dict(schema_version=1,scope='isolated_ros_fake_mapping_initialization',passed=False,
        motion_submitted=False,hardware_verified=False,production_chain_replaced=False,
        zero_facts_source='injected_fake_collector',installed_coordinator=installed.__file__)
    rclpy.init();nodes=[];executor=MultiThreadedExecutor(num_threads=2)
    thread=None;observer=None;gate=None;owner=None;errors=[]
    def wait(predicate,seconds=5.):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if errors:raise RuntimeError('isolated executor failed')
            if predicate():return
            time.sleep(.01)
        raise RuntimeError('isolated mapping observation deadline exceeded')
    def spin():
        try:executor.spin()
        except BaseException as exc:errors.append(type(exc).__name__)
    try:
        backend=rclpy.create_node('slam_toolbox');nodes.append(backend)
        adapter=rclpy.create_node('foundation_mapping_observer');nodes.append(adapter)
        for node in nodes:executor.add_node(node)
        qos=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL,reliability=ReliabilityPolicy.RELIABLE)
        topic='/test/foundation/mapping_initialization/map'
        maps=backend.create_publisher(OccupancyGrid,topic,qos)
        transforms=backend.create_publisher(TFMessage,'/tf',10)
        effects=[]
        context=LocalizationContextAuthority('fake-boot',revoke=lambda _:effects.append('revoke'))
        def zero(change_id):
            return dict(schema_version=1,change_id=change_id,boot_id='fake-boot',
                authority_generation='fake-zero-authority',generated_monotonic_s=time.monotonic(),
                final_output_zero=True,nonzero_authorized=False,stopped_verified=True,producer_quiescent=True)
        def spawn(session):
            nonlocal observer
            effects.append('prepare-zero-only')
            assert context.current()['state']=='APPLYING'
            observer=RosMappingBootstrapObserver(adapter,session_id=session,
                boot_id='fake-boot',zero_supplier=zero,map_topic=topic)
            # Own a real inert process. Fake SLAM publishers remain in this
            # test executor; this is not proof of owning a deployed SLAM stack.
            return subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(30)'],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        def invalidate(ticket):
            return context.invalidate_mapping(ticket)
        def new_owner():
            return MappingPreparationOwner(boot_id='fake-boot',spawn_paused=spawn,
                ready_probe=lambda session,pid:maps.get_subscription_count()==1 and transforms.get_subscription_count()==1,
                zero_supplier=lambda ticket:zero(ticket['change_id']),invalidate_context=invalidate)
        owner=new_owner()
        runtime=Runtime(output/'runtime','unused.sh',lambda kind:None,scan=lambda:[])
        runtime.attach_mapping_preparation(owner)
        gate=installed.LocalizationChangeCoordinator(context,mode='mapping',
            stop_evidence=lambda ticket:zero(ticket['change_id']),
            apply_native=lambda *a:(_ for _ in ()).throw(AssertionError('no disk map load')),
            prepare_mapping=runtime.prepare_mapping,observe_mapping=lambda startup:observer.observe(startup),
            mapping_confirmation=runtime.mapping_confirmation,mapping_admission=runtime.mapping_admission,
            reserve_mapping=runtime.reserve_mapping,finish_mapping=runtime.finish_mapping)
        thread=threading.Thread(target=spin,daemon=True);thread.start()
        wait(lambda:len(adapter.get_publishers_info_by_topic(topic))==1
                    and len(adapter.get_publishers_info_by_topic('/tf'))==1)
        # Fail before spawn. The installed coordinator must already own the
        # attempt so explicit cleanup can prove that no child was created.
        gate.stop_evidence=lambda ticket:dict(zero(ticket['change_id']),final_output_zero=False)
        try:gate.initialize_mapping(request_id='pre-spawn-failure')
        except AuthorityError as exc:assert exc.code=='MAPPING_ZERO_PREPARATION_UNVERIFIED'
        else:raise AssertionError('bad zero evidence admitted')
        failed=gate.status('pre-spawn-failure')
        assert owner.snapshot()['state']=='RESERVED' and owner.process is None and observer is None
        retired_before_spawn=gate.retire_mapping('pre-spawn-failure',failed['ticket']['change_id'])
        assert retired_before_spawn['cleanup']['cleanup']['created'] is False
        report['pre_spawn_retirement']=retired_before_spawn
        owner=new_owner()
        runtime.replace_mapping_preparation(owner,previous_ticket=failed['ticket'])
        gate.stop_evidence=lambda ticket:zero(ticket['change_id'])
        before=len(effects)
        row=gate.initialize_mapping(request_id='fresh-map')
        assert row['state']=='VERIFYING' and effects[before:]==['revoke','prepare-zero-only']
        assert gate.initialize_mapping(request_id='fresh-map')==row
        assert runtime.status()['mapping_preparation']['registered_process_id']==owner.process.pid
        try:runtime.switch('standby')
        except RuntimeError:pass
        else:raise AssertionError('unresolved mapping owner allowed mode switch')
        grid=OccupancyGrid();grid.header.frame_id='map'
        grid.info.width=20;grid.info.height=20;grid.info.resolution=.05
        grid.info.origin.orientation.w=1.;grid.data=[0]*400
        # A historical transient-local map must not establish a new context.
        grid.header.stamp=backend.get_clock().now().to_msg();grid.header.stamp.sec-=5
        maps.publish(grid);time.sleep(.15)
        assert observer.record is None and observer.error is None
        try:gate.confirm_mapping('fresh-map',row['ticket']['change_id'],alignment_confirmed=True)
        except AuthorityError as exc:assert exc.code=='MAPPING_FIRST_MAP_UNAVAILABLE'
        else:raise AssertionError('old map established context')
        assert context.current()['state']=='VERIFYING'
        grid.header.stamp=backend.get_clock().now().to_msg()
        transform=TransformStamped();transform.header.stamp=grid.header.stamp
        transform.header.frame_id='map';transform.child_frame_id='base_footprint'
        transform.transform.translation.x=.43;transform.transform.translation.y=-.2
        transform.transform.rotation.z=math.sin(.05);transform.transform.rotation.w=math.cos(.05)
        transforms.publish(TFMessage(transforms=[transform]));maps.publish(grid)
        wait(lambda:observer.record is not None or observer.error is not None)
        from rclpy.time import Time
        wait(lambda:observer.buffer.can_transform('map','base_footprint',Time()))
        final=gate.confirm_mapping('fresh-map',row['ticket']['change_id'],alignment_confirmed=True)
        value=final['context']
        assert value['map_bundle_digest'] is None and value['map_identity_kind']=='live_mapping_session'
        assert all(abs(a-b)<1e-6 for a,b in zip(value['departure_pose'],[.43,-.2,.1]))
        assert value['publisher_session']['node']=='/slam_toolbox'
        assert value['publisher_session']['map_gid'] not in value['publisher_session']['tf_gids']
        assert value['load_ack_verified'] is False
        # Same timestamp, changed native map content must poison this observer,
        # not silently become a second valid revision.
        changed=copy.deepcopy(grid);changed.data[0]=100;maps.publish(changed)
        wait(lambda:observer.error is not None)
        assert observer.error=='MAPPING_SOURCE_STAMP_REUSED'
        try:observer.observe(row['native_ack'])
        except AuthorityError as exc:assert exc.code=='MAPPING_SOURCE_STAMP_REUSED'
        else:raise AssertionError('contradictory source data reused')
        assert not adapter.get_publishers_info_by_topic('/cmd_vel')
        runtime.cancel_mapping_preparation()
        assert context.current()['state']=='FAULT'
        try:context.require(value['context_id'])
        except AuthorityError:pass
        else:raise AssertionError('cancelled owner retained READY context')
        retired=gate.retire_mapping('fresh-map',row['ticket']['change_id'])
        assert retired['state']=='RETIRED' and context.current()['state']=='INVALID'
        assert gate.retire_mapping('fresh-map',row['ticket']['change_id'])==retired
        assert gate.initialize_mapping(request_id='fresh-map')==retired
        assert runtime.mapping_retirement['session_id']==row['native_ack']['session_id']
        report.update(passed=True,checks=['historical_map_rejected','single_zero_preparation',
            'native_map_and_tf_confirmed','actual_departure_preserved','changed_same_stamp_rejected',
            'owner_cancel_invalidates_ready_context','owned_session_retired','retirement_replay_no_spawn',
            'registered_pre_spawn_failure_retired','explicit_owner_replacement'],
            context=value,cmd_vel_publishers=0)
    finally:
        if gate:gate.close()
        child_cleaned=owner is None
        if owner is not None:
            owner.cancel()
            try:
                child_cleaned=owner.close()['cleanup_verified'] is True
                report['context_invalidated_before_process_cleanup']=context.current()['state']!='READY'
            except Exception as exc:report['owner_cleanup_error']=type(exc).__name__+': '+str(exc)
            report['owned_preparation']=owner.snapshot()
        shutdown=executor.shutdown(timeout_sec=2.)
        if thread:thread.join(2.)
        cleaned=shutdown and not(thread and thread.is_alive())
        report.update(executor_cleaned=bool(cleaned),executor_errors=errors)
        # Never destroy active callback-owned entities.
        if cleaned:
            if observer:observer.close()
            for node in reversed(nodes):node.destroy_node()
            rclpy.shutdown()
        report['owned_inert_child_cleaned']=child_cleaned
        report['passed']=report['passed'] and bool(cleaned) and child_cleaned and not errors
        (output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path);parser.add_argument('--install',required=True,type=Path)
    args=parser.parse_args();result=run(args.output,args.install)
    print(args.output/'report.json');raise SystemExit(0 if result['passed'] else 1)
