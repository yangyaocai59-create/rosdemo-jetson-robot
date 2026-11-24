#!/usr/bin/env python3
"""Isolated installed guard check; fixed /test output, no hardware or Nav2 stack.

Run only in a fresh localhost ROS domain 100..230 with an explicit new install.
This script owns exactly its child and never signals other robot processes.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))


def run(install, output):
    domain=os.environ.get('ROS_DOMAIN_ID','')
    if not domain.isdecimal() or not 100<=int(domain)<=230 or os.environ.get('ROS_LOCALHOST_ONLY')!='1':
        raise ValueError('explicit isolated domain 100..230 and localhost-only required')
    import rclpy
    from rclpy.node import Node
    from geometry_msgs.msg import Twist
    from std_msgs.msg import String
    from framework.motion_authority import MotionAuthority
    from framework.authority_ipc import AuthorityServer
    executable=Path(install)/'rosdemo_motion_guard/lib/rosdemo_motion_guard/lease_guard_preview'
    if not executable.is_file():raise ValueError('built preview executable required')
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    child=None;node=None;server=None;rows=[];statuses=[];cleanup=False
    report=dict(scope='installed_ros_preview_only',motion_submitted=False,hardware_verified=False,
                real_cmd_vel_publishers_observed=None,software_preview_verified=False)
    rclpy.init(args=[])
    try:
        node=Node('foundation_preview_collector')
        subscription=node.create_subscription(Twist,'/test/foundation/cmd_vel',
            lambda msg:rows.append(dict(at=time.monotonic(),linear=msg.linear.x,angular=msg.angular.z)),10)
        output_subscription=node.create_subscription(String,'/test/foundation/output_state',
            lambda msg:statuses.append(json.loads(msg.data)),10)
        authority=MotionAuthority('isolated-preview-'+str(os.getpid()),'fixture-boot')
        authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
        with tempfile.TemporaryDirectory(prefix='foundation-ros-preview-') as directory:
            server=AuthorityServer(Path(directory)/'authority',authority).start()
            log=(output/'guard.log').open('wb')
            try:
                child=subprocess.Popen([str(executable),'--ros-args','-p','socket_path:='+str(server.path),
                    '-p','authority_generation:='+authority.generation,'-p','boot_id:=fixture-boot'],
                    stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                deadline=time.monotonic()+8
                while not rows and time.monotonic()<deadline:
                    rclpy.spin_once(node,timeout_sec=.02)
                    if child.poll() is not None:raise RuntimeError('preview process exited')
                if not rows:raise RuntimeError('no installed preview output')
                if node.get_publishers_info_by_topic('/cmd_vel'):
                    raise RuntimeError('unexpected real cmd_vel publisher in isolated domain')
                report['real_cmd_vel_publishers_observed']=0
                context=dict(robot_id=authority.robot_id,boot_id='fixture-boot',service_generation='fixture-manager',
                             localization_epoch='fixture-context',release_id='fixture-release',policy_digest='fixture-policy')
                receipt=authority.reserve('fixture-task',context,readiness_verified=True,source_session='fixture-producer')
                authority.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
                authority.activate(receipt,launch_receipt='fixture-launch',producer_quiescent=True)
                sequence=1;deadline=time.monotonic()+1.2
                while time.monotonic()<deadline:
                    now=time.monotonic()
                    authority.health(receipt,sequence,ready=True,context_digest=receipt['context_digest'])
                    receipt=authority.renew(receipt,sequence,service_generation='fixture-manager')
                    authority.submit(receipt,sequence,source_session='fixture-producer',generated_monotonic_s=now,linear=.1,angular=.2)
                    sequence+=1
                    until=time.monotonic()+.04
                    while time.monotonic()<until:rclpy.spin_once(node,timeout_sec=.01)
                if not any(row['linear']==.1 and row['angular']==.2 for row in rows):
                    raise RuntimeError('no authorized isolated sample observed')
                revoked=time.monotonic();authority.revoke('fixture-task')
                until=time.monotonic()+.25
                while time.monotonic()<until:rclpy.spin_once(node,timeout_sec=.01)
                # Allow one IPC/control cycle; not a mechanical stop bound.
                after=[row for row in rows if row['at']>=revoked+.12]
                if not after or any(row['linear']!=0 or row['angular']!=0 for row in after):
                    raise RuntimeError('revoked preview still nonzero')
                publications=[v['publication'] for v in statuses if v.get('publication') is not None]
                if not publications or not any(v['velocity']==[.1,0.,0.,0.,0.,.2] for v in publications):
                    raise RuntimeError('installed publication receipts missing authorized output')
                stopped=[v for v in publications if v['generated_monotonic_s']>=revoked+.12]
                if not stopped or any(v['velocity']!=[0.]*6 for v in stopped):
                    raise RuntimeError('installed publication receipts do not confirm zero output')
                if any(b['sequence']<a['sequence'] or b['generated_monotonic_s']<a['generated_monotonic_s']
                       for a,b in zip(publications,publications[1:])):
                    raise RuntimeError('installed publication sequence/time regressed')
                report.update(software_preview_verified=True,authorized_samples=sum(row['linear']!=0 for row in rows),
                              zero_samples_after_revoke=len(after),revoke_monotonic_s=revoked,
                              native_publication_receipts=len(publications),zero_receipts_after_revoke=len(stopped))
            finally:
                if child is not None:
                    if child.poll() is None:child.send_signal(signal.SIGINT)
                    try:child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.terminate()
                        try:child.wait(timeout=1)
                        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=1)
                    cleanup=child.poll() is not None
                log.close();server.close();server=None
    except Exception as exc:
        report['error']=type(exc).__name__+': '+str(exc)
    finally:
        if server is not None:server.close()
        if node is not None:node.destroy_node()
        rclpy.try_shutdown()
        report['owned_child_cleanup_verified']=cleanup
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        (output/'preview_samples.json').write_text(json.dumps(rows,indent=2)+'\n')
        (output/'publication_status.json').write_text(json.dumps(statuses,indent=2)+'\n')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    report=run(args.install,args.output)
    print(args.output/'report.json')
    return 0 if report['software_preview_verified'] and report['owned_child_cleanup_verified'] else 1


if __name__=='__main__':raise SystemExit(main())
