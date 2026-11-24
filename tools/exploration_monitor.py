#!/usr/bin/env python3
"""Record one supervised exploration session; explicitly starts only when requested."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import time

from action_msgs.srv import CancelGoal
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import Twist, PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry
from nav2_msgs.action import NavigateToPose
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import LaserScan, JointState
from std_msgs.msg import String
from std_srvs.srv import SetBool
from tf2_msgs.msg import TFMessage
from visualization_msgs.msg import MarkerArray


class Monitor(Node):
    def __init__(self, path, max_history=None):
        super().__init__('exploration_trial_monitor')
        self.file = path.open('w')
        self.begin = time.monotonic()
        self.state = {}
        self.rows = defaultdict(list)
        self.max_history = max_history
        self.total_samples = Counter()
        self.latest_diagnostics = {}
        self.latest_map = None
        self.subs = []
        sensor = qos_profile_sensor_data
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for topic in ('/cmd_vel', '/navigation/cmd_vel_preview', '/navigation/cmd_vel_raw'):
            self.subs.append(self.create_subscription(Twist, topic,
                lambda m, t=topic: self.record(t, {'vx': m.linear.x, 'wz': m.angular.z}), 100))
        for topic in ('/odom', '/wheel/odometry'):
            self.subs.append(self.create_subscription(Odometry, topic,
                lambda m, t=topic: self.odom(t, m), sensor))
        self.subs += [
            self.create_subscription(PoseWithCovarianceStamped, '/pose', self.match_pose, sensor),
            self.create_subscription(String, '/exploration/state', self.status, latched),
            self.create_subscription(LaserScan, '/scan', self.scan, sensor),
            self.create_subscription(OccupancyGrid, '/map', self.map, latched),
            self.create_subscription(DiagnosticArray, '/diagnostics', self.diagnostics, 100),
            self.create_subscription(JointState, '/joint_states', lambda m: self.record(
                '/joint_states', {'stamp': m.header.stamp.sec+m.header.stamp.nanosec/1e9,
                                  'position': list(m.position), 'velocity': list(m.velocity)}), sensor),
            self.create_subscription(MarkerArray, '/explore/frontiers', lambda m: self.record(
                '/explore/frontiers', {'markers': len(m.markers)}), 10),
            self.create_subscription(TFMessage, '/tf', self.tf, sensor)]
        self.enable_client = self.create_client(SetBool, '/exploration/set_enabled')
        self.cancel_client = self.create_client(CancelGoal, '/navigate_to_pose/_action/cancel_goal')

    def record(self, topic, values):
        row = {'topic': topic, 'elapsed_s': time.monotonic()-self.begin,
               'receive_wall_s': time.time(), **values}
        self.rows[topic].append(row)
        self.total_samples[topic] += 1
        if self.max_history and len(self.rows[topic])>self.max_history:
            del self.rows[topic][0:len(self.rows[topic])-self.max_history]
        self.file.write(json.dumps(row)+'\n')

    def odom(self, topic, msg):
        q = msg.pose.pose.orientation
        self.record(topic, {'stamp': msg.header.stamp.sec+msg.header.stamp.nanosec/1e9,
                            'x': msg.pose.pose.position.x, 'y': msg.pose.pose.position.y,
                            'yaw': math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z)),
                            'vx': msg.twist.twist.linear.x, 'wz': msg.twist.twist.angular.z})

    def status(self, msg):
        self.state = json.loads(msg.data)
        values = dict(self.state)
        values['session_elapsed_s'] = values.pop('elapsed_s', 0.0)
        self.record('/exploration/state', values)

    def match_pose(self, msg):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec/1e9
        q = msg.pose.pose.orientation
        self.record('/pose', {'stamp': stamp, 'source_age_s': time.time()-stamp,
                             'x': msg.pose.pose.position.x, 'y': msg.pose.pose.position.y,
                             'yaw': math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))})

    def scan(self, msg):
        valid = [r for r in msg.ranges if math.isfinite(r) and msg.range_min <= r <= msg.range_max]
        self.record('/scan', {'stamp': msg.header.stamp.sec+msg.header.stamp.nanosec/1e9,
                             'valid_ranges': len(valid), 'nearest_range_m': min(valid) if valid else None})

    def map(self, msg):
        counts = Counter(msg.data)
        self.latest_map = {'width': msg.info.width, 'height': msg.info.height,
                           'resolution': msg.info.resolution,
                           'known_cells': len(msg.data)-counts[-1],
                           'occupied_cells': sum(v for k,v in counts.items() if k>=65)}
        self.record('/map', self.latest_map)

    def diagnostics(self, msg):
        for status in msg.status:
            level = status.level[0] if isinstance(status.level, bytes) else int(status.level)
            d = {'name': status.name, 'level': level, 'message': status.message,
                 'values': {x.key:x.value for x in status.values}}
            self.latest_diagnostics[status.name] = d
            self.record('/diagnostics', d)

    def tf(self, msg):
        for t in msg.transforms:
            if (t.header.frame_id, t.child_frame_id) in (
                    ('map','odom'), ('odom','base_footprint')):
                self.record('/tf', {'parent': t.header.frame_id, 'child': t.child_frame_id,
                                     'stamp': t.header.stamp.sec+t.header.stamp.nanosec/1e9})

    def spin_for(self, seconds):
        until = time.monotonic()+seconds
        while time.monotonic() < until:
            rclpy.spin_once(self, timeout_sec=0.05)

    def set_enabled(self, enabled):
        if not self.enable_client.wait_for_service(timeout_sec=3):
            raise RuntimeError('Exploration control service unavailable')
        f = self.enable_client.call_async(SetBool.Request(data=enabled))
        rclpy.spin_until_future_complete(self, f, timeout_sec=5)
        if not f.done() or f.result() is None or not f.result().success:
            raise RuntimeError('Exploration request failed: '+str(f.result()))
        self.record('control', {'enabled': enabled, 'response': f.result().message})

    def summary(self):
        result = {'state': self.state, 'latest_diagnostics': self.latest_diagnostics,
                  'map': self.latest_map, 'topics': {}, 'publishers': {}}
        for topic, rows in self.rows.items():
            if not rows:
                continue
            d = {'samples':len(rows),'total_samples':self.total_samples[topic],'window_limited':bool(self.max_history and self.total_samples[topic]>len(rows))}
            if len(rows)>1:
                d['receive_hz']=(len(rows)-1)/(rows[-1]['elapsed_s']-rows[0]['elapsed_s'])
                d['receive_max_gap_s']=max(b['elapsed_s']-a['elapsed_s'] for a,b in zip(rows,rows[1:]))
            if 'vx' in rows[0]:
                d['max_abs_vx']=max(abs(r['vx']) for r in rows)
                d['max_abs_wz']=max(abs(r['wz']) for r in rows)
                d['last_vx_wz']=[rows[-1]['vx'],rows[-1]['wz']]
                d['nonzero_samples']=sum(abs(r['vx'])+abs(r['wz'])>1e-8 for r in rows)
            if 'x' in rows[0]:
                d['start_pose']=[rows[0]['x'],rows[0]['y'],rows[0]['yaw']]
                d['end_pose']=[rows[-1]['x'],rows[-1]['y'],rows[-1]['yaw']]
                d['estimated_path_m']=sum(math.hypot(b['x']-a['x'],b['y']-a['y']) for a,b in zip(rows,rows[1:]))
                d['unwrapped_yaw_delta_deg']=math.degrees(sum(math.remainder(b['yaw']-a['yaw'],2*math.pi) for a,b in zip(rows,rows[1:])))
            result['topics'][topic]=d
        for topic in ('/cmd_vel','/map','/odom','/scan','/wheel/odometry','/tf'):
            result['publishers'][topic]=[p.node_name for p in self.get_publishers_info_by_topic(topic)]
        return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--exercise-seconds', type=float, default=0)
    parser.add_argument('--allow-motion', action='store_true')
    args=parser.parse_args()
    rclpy.init()
    node=Monitor(args.output.with_suffix('.jsonl'))
    attempted=False
    error=None
    try:
        until=time.monotonic()+50
        while time.monotonic()<until:
            node.spin_for(0.2)
            if node.state and not node.state['ready_error']:
                break
        if not node.state or node.state['ready_error']:
            raise RuntimeError('Not ready: '+str(node.state))
        if bool(node.state['motion_output']) != args.allow_motion:
            raise RuntimeError('Motion output mode differs from explicit monitor option')
        node.spin_for(3)
        if args.exercise_seconds:
            attempted=True
            node.set_enabled(True)
            # A reused session still has a latched paused state with positive
            # elapsed time. Wait for a fresh state before deciding it stopped.
            until_started=time.monotonic()+3
            while time.monotonic()<until_started and not node.state.get('enabled',False):
                node.spin_for(0.1)
            if not node.state.get('enabled',False):
                raise RuntimeError('Session did not report enabled after start request')
            until=time.monotonic()+args.exercise_seconds
            while time.monotonic()<until:
                node.spin_for(0.2)
                if node.state.get('elapsed_s',0)>0 and not node.state.get('enabled',False):
                    break
            node.set_enabled(False)
        node.spin_for(3)
    except Exception as exc:
        error=repr(exc)
        raise
    finally:
        if attempted:
            try:
                node.set_enabled(False)
                node.spin_for(2)
            except Exception as exc:
                node.record('cleanup_error', {'error':repr(exc)})
                if node.cancel_client.service_is_ready():
                    f=node.cancel_client.call_async(CancelGoal.Request())
                    rclpy.spin_until_future_complete(node,f,timeout_sec=3)
        result=node.summary()
        result['error']=error
        args.output.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'state':result['state'],'topics':result['topics'],
                          'publishers':result['publishers'],'error':error},indent=2))
        node.file.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__=='__main__':
    main()
