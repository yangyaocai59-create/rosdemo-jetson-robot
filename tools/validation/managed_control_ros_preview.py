#!/usr/bin/env python3
"""Original Manager + inherited health + owned DDS tap + installed final gate.

Only fake sensors/navigation, isolated localhost domain and /test/foundation
velocities. No hardware, real Nav2 goals, production server or real cmd_vel.
An unknown final handoff intentionally retains ownership in DRAINING.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'tools/tasks'))


def run(install,output):
    if os.environ.get('ROS_LOCALHOST_ONLY')!='1' or not 100<=int(os.environ.get('ROS_DOMAIN_ID','-1'))<=230:
        raise ValueError('isolated localhost ROS domain required')
    from framework.installed_release import attest_install,attest_executable,verify_install
    from framework.authority_protocol import AuthorityError
    from framework.motion_authority import MotionAuthority
    from framework.authority_ipc import AuthorityServer
    from runtime.control_observations import RuntimeControlObservations
    from runtime.control_ros_observer import RosControlObserver
    from runtime.managed_control import RuntimeManagedControl
    from task_manager import Manager
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan,JointState
    from nav_msgs.msg import Odometry
    from std_msgs.msg import String
    from geometry_msgs.msg import Twist,TransformStamped
    from tf2_ros import TransformBroadcaster
    from ament_index_python.packages import get_package_prefix
    import rosdemo_motion_guard
    install=Path(install).resolve()
    if (Path(get_package_prefix('rosdemo_navigation')).resolve()!=install/'rosdemo_navigation'
            or not Path(rosdemo_motion_guard.__file__).resolve().is_relative_to(install/'rosdemo_motion_guard')):
        raise ValueError('mixed installed ROS overlay in isolated preview')
    # L2 observes a specific artifact tree; it cannot recover/override a failed
    # source-to-build receipt or assert this prefix is deployable. The separate
    # frozen-release inspector remains mandatory for packaging/activation.
    manifest=attest_install(install,source_release_id='unverified-isolated-fixture',
        expected_packages=['rosdemo_motion_guard','rosdemo_task_interfaces','rosdemo_navigation'])
    attestation=attest_executable(manifest,'velocity_source_tap',
        'rosdemo_navigation/lib/rosdemo_navigation/velocity_source_tap')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    phase=output/'phase';phase.write_text('OBSERVING')
    authority=MotionAuthority('isolated-managed-'+str(os.getpid()),'fixture-boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id=authority.robot_id,boot_id=authority.boot_id,service_generation='fixture-manager',
        localization_epoch='fixture-epoch',release_id=manifest['observed_source_release_id'],policy_digest='fixture-policy')
    store=RuntimeControlObservations(context,authority_generation=authority.generation)
    prefix='/test/foundation/managed'
    topics={key:prefix+'/'+key for key in ('scan','odom','wheels','safety')}
    topics.update(output='/test/foundation/output_state',cmd_vel='/test/foundation/cmd_vel')
    raw_topic,guarded_topic=prefix+'/raw',prefix+'/guarded'
    report=dict(schema_version=1,passed=False,scope='isolated_original_manager_fake_navigation_real_ros_chain',
        motion_submitted=False,hardware_verified=False,production_chain_replaced=False,
        loaded_memory_code_verified=False,source_release_id=manifest['observed_source_release_id'])
    report.update(source_to_build_binding_verified=False,installed_tree_digest=manifest['installed_tree_digest'])
    rclpy.init(args=[])
    remaps=['--ros-args','-r','/tf:='+prefix+'/tf','-r','/tf_static:='+prefix+'/tf_static']
    producer=rclpy.create_node('fake_managed_control_inputs',cli_args=remaps)
    observer=rclpy.create_node('managed_control_runtime_ports',cli_args=remaps)
    executor=MultiThreadedExecutor(num_threads=4)
    for node in (producer,observer):executor.add_node(node)
    spin_errors=[]
    def spin():
        try:executor.spin()
        except BaseException as exc:spin_errors.append(type(exc).__name__)
    thread=threading.Thread(target=spin,daemon=True)
    server=child=control=manager=port=timer=socket_dir=None;guard_log=None;sequence=0;rows=[]
    authority_trace=[]
    native_submit=authority.submit
    def traced_submit(receipt,command_sequence,**command):
        at=time.monotonic()
        row=dict(at=at,sequence=command_sequence,source_age_s=at-command['generated_monotonic_s'],
                 linear=command['linear'],angular=command['angular'])
        try:return native_submit(receipt,command_sequence,**command)
        except Exception as exc:
            row['reason_code']=getattr(exc,'code',type(exc).__name__);raise
        finally:
            if len(authority_trace)<2048:authority_trace.append(row)
    authority.submit=traced_submit
    pubs={key:producer.create_publisher(kind,topics[key],qos) for key,kind,qos in (
        ('scan',LaserScan,qos_profile_sensor_data),('odom',Odometry,qos_profile_sensor_data),
        ('wheels',JointState,qos_profile_sensor_data),
        ('safety',String,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)))}
    raw=producer.create_publisher(Twist,raw_topic,1);guarded=producer.create_publisher(Twist,guarded_topic,1)
    broadcaster=TransformBroadcaster(producer)
    subscription=observer.create_subscription(Twist,topics['cmd_vel'],
        lambda msg:rows.append(dict(at=time.monotonic(),linear=msg.linear.x,angular=msg.angular.z)),10)
    def emit():
        nonlocal sequence
        stamp=producer.get_clock().now().to_msg()
        scan=LaserScan();scan.header.frame_id='laser';scan.header.stamp=stamp
        scan.range_min=.1;scan.range_max=10.;scan.ranges=[2.]*12;pubs['scan'].publish(scan)
        odom=Odometry();odom.header.frame_id='odom';odom.child_frame_id='base_footprint'
        odom.header.stamp=stamp;odom.pose.pose.orientation.w=1.;pubs['odom'].publish(odom)
        wheels=JointState();wheels.header.stamp=stamp;wheels.name=['lf','lr','rf','rr'];wheels.velocity=[0.]*4
        pubs['wheels'].publish(wheels)
        transform=TransformStamped();transform.header.stamp=stamp;transform.header.frame_id='map'
        transform.child_frame_id='base_footprint';transform.transform.rotation.w=1.;broadcaster.sendTransform(transform)
        data=dict(status_schema_version=2,ready_error='',ready_error_code='NONE',enabled=False,
            motion_output=True,external_navigation=True,control_observation=dict(schema_version=1,
                session='fixture-supervisor',sequence=sequence,generated_monotonic_s=time.monotonic()))
        pubs['safety'].publish(String(data=json.dumps(data)));sequence+=1
        message=Twist()
        if phase.read_text().strip()=='NAVIGATING':message.linear.x=.1;message.angular.z=.2
        raw.publish(message);time.sleep(.006);guarded.publish(message)
    def wait(predicate,seconds=7):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.01)
        raise RuntimeError('managed ROS preview deadline')
    try:
        assert not observer.get_publishers_info_by_topic('/cmd_vel')
        socket_dir=tempfile.TemporaryDirectory(prefix='managed-preview-')
        server=AuthorityServer(Path(socket_dir.name)/'authority',authority).start()
        guard_log=(output/'guard.log').open('wb')
        binary=install/'rosdemo_motion_guard/lib/rosdemo_motion_guard/lease_guard_preview'
        child=subprocess.Popen([str(binary),'--ros-args','-p','socket_path:='+str(server.path),
            '-p','authority_generation:='+authority.generation,'-p','boot_id:=fixture-boot'],
            stdin=subprocess.DEVNULL,stdout=guard_log,stderr=subprocess.STDOUT,start_new_session=True)
        port=RosControlObserver(observer,store,localization_current=lambda:dict(context),
            topics=topics,wheel_names=('lf','lr','rf','rr'))
        timer=producer.create_timer(.04,emit);thread.start()
        def ready_output():
            try:return store.output()['ready']
            except AuthorityError:return False
        wait(ready_output);time.sleep(.65)
        worker=output/'worker.py'
        worker.write_text('import os,sys,time,signal\nfrom pathlib import Path\n'
            'sys.path.insert(0,'+repr(str(ROOT/'tools'))+')\n'
            'from framework.execution_health import ExecutionHealthSender\n'
            'from framework.navigation_observation import from_transport_report\n'
            'from skills.navigation_goal import NavigationGoalLedger\n'
            'task=os.environ["ROSDEMO_TASK_ID"]; ledger=NavigationGoalLedger(); count=0\n'
            's=ExecutionHealthSender.from_fd(int(os.environ["ROSDEMO_EXECUTOR_HEALTH_FD"]),expected_task_id=task)\n'
            'def nav():\n return from_transport_report(dict(schema_version=1,task_id=task,goal_count=count,current=ledger.snapshot(),errors=[],closed=False,scope="task_local_action_identity",motion_authorization=False,stopped_verified=None,cross_process_ownership_proven=False))\n'
            # Match the production activation_pump: waiting for ACTIVE still
            # emits fresh READY_PAUSED progress. A single old startup packet
            # cannot stand in for continuous initialization readiness.
            'def ready_pump(seconds):\n s.report("READY_PAUSED",ready=True,navigation=nav());time.sleep(min(seconds,.02))\n'
            's.report("READY_PAUSED",ready=True,navigation=nav());s.wait_active(pump=ready_pump)\n'
            'until=time.monotonic()+.7\n'
            'while time.monotonic()<until:\n s.report("OBSERVING",ready=True,navigation=nav());time.sleep(.04)\n'
            'key=(task,"navigate-1","ab"*16);ledger.begin(*key);ledger.submission_result(*key,True);count=1\n'
            'until=time.monotonic()+4\n'
            'while time.monotonic()<until:\n s.report("NAVIGATING",ready=True,navigation=nav());Path('+repr(str(phase))+').write_text("NAVIGATING");time.sleep(.04)\n')
        launcher=output/'launcher.sh';launcher.write_text('#!/bin/bash\nexec /usr/bin/python3 '+repr(str(worker))+'\n')
        control=RuntimeManagedControl(authority,node=observer,observations=store,context_supplier=lambda:dict(context),
            tap_attestation=attestation,handoff_supplier=lambda task,since:None,
            source_options=dict(raw_topic=raw_topic,guarded_topic=guarded_topic,sample_prefix=prefix+'/observations'))
        manager=Manager(output/'state',output/'photos',launcher,preflight=lambda _:dict(ready=True),execution_guard=control)
        control.attach_manager(manager)
        task=manager.start(dict(task='find_bottle',allow_motion=True,request_id='isolated-managed-control'))['id']
        def sustained_preview():
            nonzero=[row for row in rows if row['linear']==.1 and row['angular']==.2]
            return len(nonzero)>=20 and nonzero[-1]['at']-nonzero[0]['at']>=.7
        wait(sustained_preview)
        assert authority.snapshot()['state']=='ACTIVE',control.snapshot()
        revoked=time.monotonic();manager.signal_task_cancel(task);phase.write_text('OBSERVING')
        wait(lambda:control.source.snapshot()['cleanup_complete'] is True)
        time.sleep(.2)
        tail=[row for row in rows if row['at']>=revoked+.12]
        assert tail and all(row['linear']==0. and row['angular']==0. for row in tail)
        assert authority.snapshot()['state']=='DRAINING' and control.receipt is not None
        assert manager.motion_ownership.inspect()['state']=='reserved'
        assert not observer.get_publishers_info_by_topic('/cmd_vel')
        report.update(passed=True,nonzero_preview_samples=sum(row['linear']!=0. for row in rows),
            zero_samples_after_revoke=len(tail),final_handoff_unknown_retains_owner=True,
            cmd_vel_publishers=0,control=control.snapshot())
    except Exception as exc:
        report.update(error=type(exc).__name__+': '+str(exc),observations=store.snapshot(),
            control=control.snapshot() if control else None)
    finally:
        if manager is not None:
            if control.task_id is not None:control.revoke(control.task_id)
            if manager.process is not None:
                if manager.process.poll() is None:manager.process.terminate()
                manager.process.wait(timeout=2)
            if manager.log:manager.log.close()
            manager.motion_ownership.close_without_release()
        if control and control.source is not None:
            control.source_stop.set();control.source.tap.done.wait(3)
            report['owned_tap_cleaned']=control.source.snapshot()['owned_group_gone'] is True
        if child is not None:
            if child.poll() is None:child.send_signal(signal.SIGINT)
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if child.poll() is None:child.kill()
                child.wait(timeout=1)
            report['owned_guard_cleaned']=child.poll() is not None
        if guard_log:guard_log.close()
        if server:server.close()
        if socket_dir:socket_dir.cleanup()
        shutdown_complete=executor.shutdown(timeout_sec=2)
        if thread.ident is not None:thread.join(2)
        report['executor_errors']=list(spin_errors)
        report['executor_shutdown_complete']=shutdown_complete is True
        report['owned_executor_cleaned']=shutdown_complete is True and not thread.is_alive() and not spin_errors
        if timer:producer.destroy_timer(timer)
        if port:port.close()
        for node in (observer,producer):node.destroy_node()
        rclpy.try_shutdown()
        report['installed_tree_unchanged']=verify_install(manifest)['verified']
        report['passed']=report['passed'] and all(report.get(k) is True for k in (
            'owned_tap_cleaned','owned_guard_cleaned','owned_executor_cleaned','installed_tree_unchanged'))
        (output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        (output/'preview_samples.json').write_text(json.dumps(rows,indent=2)+'\n')
        (output/'authority_trace.json').write_text(json.dumps(authority_trace,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();value=run(args.install,args.output)
    print(args.output/'report.json');raise SystemExit(0 if value['passed'] else 1)
