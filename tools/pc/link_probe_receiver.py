#!/usr/bin/env python3
"""Jetson read-only DDS timing receiver. Run with system ROS sourced."""
import argparse
import json
import os
import socket
import struct
from pathlib import Path
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True)
    parser.add_argument('--timeout',type=float,default=900)
    parser.add_argument('--udp-port',type=int,default=0)
    parser.add_argument('--udp-bind',default='0.0.0.0')
    args=parser.parse_args()
    import rclpy
    from rclpy.qos import QoSProfile,ReliabilityPolicy
    from std_msgs.msg import String
    out=Path(args.out).resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/'link_probe.json').exists():
        parser.error('Output already exists; choose a new directory')
    rclpy.init(args=[]);node=rclpy.create_node('rosdemo_link_probe_receiver')
    start=time.monotonic();rows=[];completed={};last_data=start;first_data=None
    loop_gaps=[];previous_loop_ns=time.monotonic_ns()
    topics=['reliable','best_effort']
    udp=None
    kernel_timestamp_enabled=False
    if args.udp_port:
        udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,1024*1024)
        # Linux SO_TIMESTAMPNS_NEW from asm-generic/socket.h: two int64 timespec fields.
        try:
            udp.setsockopt(socket.SOL_SOCKET,64,1)
            kernel_timestamp_enabled=True
        except OSError:
            pass
        udp.bind((args.udp_bind,args.udp_port));udp.setblocking(False)
        topics.append('udp')

    def receive(topic,payload,kernel_ns=None):
        nonlocal last_data,first_data
        try:data=json.loads(payload)
        except (ValueError,TypeError):return
        if not isinstance(data,dict):return
        if data.get('kind')=='sample' and not all(isinstance(data.get(k),int)
            for k in ['seq','source_monotonic_ns']):return
        now=time.monotonic()
        if data.get('kind')=='sample':
            first_data=first_data or now
            row=dict(data,topic=topic,receive_monotonic_ns=time.monotonic_ns())
            if kernel_ns is not None:
                row.update(kernel_receive_wall_ns=kernel_ns,
                           userspace_backlog_ms=(time.time_ns()-kernel_ns)/1e6)
            rows.append(row)
            last_data=now
        elif data.get('kind')=='complete':
            completed[topic]=data

    subs=[]
    for topic,policy in [('reliable',ReliabilityPolicy.RELIABLE),
                          ('best_effort',ReliabilityPolicy.BEST_EFFORT)]:
        subs.append(node.create_subscription(String,'/rosdemo/link_probe/'+topic,
            lambda m,t=topic:receive(t,m.data),QoSProfile(depth=1,reliability=policy)))
    (out/'ready.json').write_text(json.dumps({'ready':True,'domain':int(os.environ.get('ROS_DOMAIN_ID','0')),
        'topics':['/rosdemo/link_probe/reliable','/rosdemo/link_probe/best_effort'],
        'udp_bind':args.udp_bind if udp else None,'udp_port':args.udp_port if udp else None,
        'kernel_timestamp_enabled':kernel_timestamp_enabled,
        'chassis_commands_sent':False},indent=2)+'\n')
    while time.monotonic()-start<args.timeout and not (out/'recording.stop').exists():
        loop_ns=time.monotonic_ns()
        if loop_ns-previous_loop_ns>100_000_000:
            loop_gaps.append({'elapsed':time.monotonic()-start,
                              'gap_ms':(loop_ns-previous_loop_ns)/1e6})
        previous_loop_ns=loop_ns
        rclpy.spin_once(node,timeout_sec=.03)
        if udp:
            for _ in range(100):
                try:payload,ancillary,flags,address=udp.recvmsg(16384,socket.CMSG_SPACE(16))
                except BlockingIOError:break
                kernel_ns=None
                for level,kind,value in ancillary:
                    if level==socket.SOL_SOCKET and kind==64 and len(value)>=16:
                        sec,nsec=struct.unpack('=qq',value[:16]);kernel_ns=sec*10**9+nsec
                try:receive('udp',payload.decode(),kernel_ns)
                except UnicodeDecodeError:continue
        if len(completed)==len(topics) and time.monotonic()-last_data>2:
            break
        if first_data and time.monotonic()-first_data>150:
            break
    summary={}
    for topic in topics:
        data=[x for x in rows if x['topic']==topic]
        gaps=[{'previous_seq':a['seq'],'next_seq':b['seq'],
               'receive_gap_ms':(b['receive_monotonic_ns']-a['receive_monotonic_ns'])/1e6,
               'source_gap_between_received_records_ms':(b['source_monotonic_ns']-a['source_monotonic_ns'])/1e6}
              for a,b in zip(data,data[1:]) if a['run']==b['run']]
        summary[topic]={'received':len(data),'sender_report':completed.get(topic),
            'max_receive_gap_ms':max((g['receive_gap_ms'] for g in gaps),default=None),
            'sender_max_send_gap_ms':completed.get(topic,{}).get('source_max_gap_ms'),
            'max_source_gap_between_received_records_ms':max((g['source_gap_between_received_records_ms'] for g in gaps),default=None),
            'gaps_over_150ms':[g for g in gaps if g['receive_gap_ms']>150],
            'sequence_skips':sum(max(0,b['seq']-a['seq']-1) for a,b in zip(data,data[1:]) if a['run']==b['run'])}
        if topic=='udp':
            kernel_rows=[r for r in data if 'kernel_receive_wall_ns' in r]
            kernel_gaps=[(b['kernel_receive_wall_ns']-a['kernel_receive_wall_ns'])/1e6
                         for a,b in zip(kernel_rows,kernel_rows[1:]) if a['run']==b['run']]
            summary[topic].update(
                max_kernel_receive_gap_ms=max(kernel_gaps,default=None),
                max_userspace_backlog_ms=max((r['userspace_backlog_ms'] for r in kernel_rows),default=None),
                kernel_timestamp_count=len(kernel_rows))
    report={'duration_s':time.monotonic()-start,'summary':summary,'rows':rows,
        'limits':'Source and receive intervals use separate monotonic clocks; no one-way latency or physical motion claim.',
        'chassis_commands_sent':False}
    report['first_sample_elapsed_s']=first_data-start if first_data else None
    report['receiver_loop_gaps_over100ms']=loop_gaps
    (out/'link_probe.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(summary,indent=2),flush=True)
    if udp:udp.close()
    node.destroy_node();rclpy.shutdown()


if __name__=='__main__':
    main()
