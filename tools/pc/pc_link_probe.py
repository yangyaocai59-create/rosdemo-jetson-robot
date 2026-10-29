#!/usr/bin/env python3
"""PC-only DDS timing probe. Publishes diagnostic strings, never /cmd_vel."""
import argparse
import json
import socket
import time
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=45.0)
    parser.add_argument('--udp-target', default='', help='Optional Jetson IPv4 address for simultaneous raw UDP')
    parser.add_argument('--udp-port', type=int, default=49501)
    args = parser.parse_args()
    if not 1.0 <= args.seconds <= 120.0:
        parser.error('--seconds must be between 1 and 120')
    import rclpy
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    rclpy.init(args=[])
    node = rclpy.create_node('rosdemo_pc_link_probe')
    pubs = {
        kind: node.create_publisher(String, '/rosdemo/link_probe/'+kind,
            QoSProfile(depth=1, reliability=policy))
        for kind, policy in [('reliable', ReliabilityPolicy.RELIABLE),
                             ('best_effort', ReliabilityPolicy.BEST_EFFORT)]}
    run = uuid.uuid4().hex
    udp = socket.socket(socket.AF_INET,socket.SOCK_DGRAM) if args.udp_target else None
    try:
        print('Waiting for Jetson diagnostic receiver (up to 15 s)...', flush=True)
        deadline = time.monotonic()+15
        while time.monotonic()<deadline:
            rclpy.spin_once(node, timeout_sec=.05)
            if all(p.get_subscription_count()>0 for p in pubs.values()):
                break
        else:
            print('Receiver not discovered. Check ROS domain/network; no chassis commands sent.', flush=True)
            return 1
        print(f'Probe started: {args.seconds:g} s, 20 Hz, diagnostic topics only. Keep RViz open.', flush=True)
        start = time.monotonic()
        next_send = start
        seq = 0
        source_times = []
        while time.monotonic()-start<args.seconds:
            now = time.monotonic()
            if now < next_send:
                rclpy.spin_once(node, timeout_sec=min(.005,next_send-now))
                continue
            source_times.append(time.monotonic_ns())
            msg = String()
            msg.data = json.dumps({'kind':'sample','run':run,'seq':seq,
                'source_monotonic_ns':source_times[-1], 'source_wall_ns':time.time_ns(),
                'host':socket.gethostname()},separators=(',',':'))
            if udp:
                udp.sendto(msg.data.encode(),(args.udp_target,args.udp_port))
            for pub in pubs.values():
                pub.publish(msg)
            seq += 1
            next_send += .05
            if next_send < time.monotonic():
                next_send = time.monotonic()+.05
        done = String()
        done.data = json.dumps({'kind':'complete','run':run,'sent':seq,
            'source_max_gap_ms':max((b-a)/1e6 for a,b in zip(source_times,source_times[1:]))})
        for _ in range(3):
            if udp:
                udp.sendto(done.data.encode(),(args.udp_target,args.udp_port))
            for pub in pubs.values():
                pub.publish(done)
            rclpy.spin_once(node,timeout_sec=.05)
        print(done.data,flush=True)
        print('Probe finished. Vehicle was not commanded to move.',flush=True)
        return 0
    except KeyboardInterrupt:
        print('Probe cancelled. No chassis commands sent.',flush=True)
        return 130
    finally:
        if udp:
            udp.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__=='__main__':
    raise SystemExit(main())
