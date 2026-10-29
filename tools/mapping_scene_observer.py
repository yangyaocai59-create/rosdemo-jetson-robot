"""Read-only mapping acceptance capture; query original scan time after 150 ms.
Usage: python3 tools/mapping_scene_observer.py OUTPUT_DIRECTORY SECONDS
Never creates a command publisher.
"""
from collections import deque
from pathlib import Path
import json, math, time, sys
import numpy as np
import rclpy
from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
from nav_msgs.msg import OccupancyGrid, Odometry
from sensor_msgs.msg import LaserScan, Imu, JointState
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import PoseWithCovarianceStamped, Twist
from tf2_msgs.msg import TFMessage
from tf2_ros import Buffer, TransformListener
from rcl_interfaces.srv import GetParameters

out = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent
out.mkdir(parents=True, exist_ok=True)
duration = float(sys.argv[2]) if len(sys.argv)>2 else 900.0
rclpy.init()
n = rclpy.create_node('mapping_acceptance_scene_readonly')
buf = Buffer()
listener = TransformListener(buf, n)
start = time.monotonic()
maps, scans, odoms, imus, wheels, diagnostics, poses = [], [], [], [], [], [], []
commands = []
pending = deque()
accept_scans = True
arrays, edge_counts = {}, {}


def stamp(msg):
    return msg.sec * 10**9 + msg.nanosec


def yaw(q):
    return math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))


def transform(parent, child, when):
    t = buf.lookup_transform(parent, child, when)
    p, q = t.transform.translation, t.transform.rotation
    return {'xyz': [p.x,p.y,p.z], 'xyzw': [q.x,q.y,q.z,q.w],
            'yaw': yaw(q), 'stamp_ns': stamp(t.header.stamp)}


def onmap(m):
    key = 'map_'+str(len(maps))
    arrays[key] = np.asarray(m.data, dtype=np.int8).reshape(m.info.height, m.info.width)
    maps.append({'elapsed': time.monotonic()-start, 'key': key,
                 'stamp_ns': stamp(m.header.stamp), 'frame': m.header.frame_id,
                 'resolution': m.info.resolution,
                 'origin': [m.info.origin.position.x, m.info.origin.position.y,
                            yaw(m.info.origin.orientation)]})


def onscan(m):
    if not accept_scans:
        return
    now = time.monotonic()
    row = {'elapsed': now-start, 'stamp_ns': stamp(m.header.stamp),
           'age_s': (n.get_clock().now().nanoseconds-stamp(m.header.stamp))/1e9,
           'frame': m.header.frame_id, 'angle_min': m.angle_min,
           'angle_increment': m.angle_increment, 'scan_time': m.scan_time,
           'time_increment': m.time_increment, 'range_min': m.range_min,
           'range_max': m.range_max, 'map_index': len(maps)-1}
    arrays['ranges_'+str(len(scans))] = np.asarray(m.ranges, dtype=np.float32)
    scans.append(row)
    pending.append((row, m.header.stamp, now + .15, now + .65))


def check_pending_tf():
    while pending and time.monotonic() >= pending[0][2]:
        row, source_stamp, _, deadline = pending.popleft()
        row['tf_query_delay_s'] = time.monotonic() - start - row['elapsed']
        try:
            when = rclpy.time.Time.from_msg(source_stamp)
            row['map_laser'] = transform('map', row['frame'], when)
            row['map_base'] = transform('map', 'base_footprint', when)
            row['odom_base'] = transform('odom', 'base_footprint', when)
            row['map_odom'] = transform('map', 'odom', when)
        except Exception as e:
            # A fixed 150 ms delay can still precede a transform by a few ms.
            # Retry the original source timestamp briefly; never substitute latest TF.
            if 'extrapolation into the future' in str(e) and time.monotonic() < deadline:
                row['tf_future_retries'] = row.get('tf_future_retries', 0) + 1
                pending.append((row, source_stamp, time.monotonic() + .02, deadline))
            else:
                row['tf_error'] = str(e)


def onodom(m):
    odoms.append({'elapsed': time.monotonic()-start, 'stamp_ns': stamp(m.header.stamp),
                  'x': m.pose.pose.position.x, 'y': m.pose.pose.position.y,
                  'yaw': yaw(m.pose.pose.orientation),
                  'vx': m.twist.twist.linear.x, 'wz': m.twist.twist.angular.z})


def ontf(m):
    for t in m.transforms:
        edge = t.header.frame_id+' -> '+t.child_frame_id
        edge_counts[edge] = edge_counts.get(edge, 0) + 1


def command(m):
    commands.append({'elapsed':time.monotonic()-start,
                     'vx':m.linear.x, 'wz':m.angular.z})


subs = [
    n.create_subscription(Twist, '/cmd_vel', command, qos_profile_sensor_data),
    n.create_subscription(OccupancyGrid, '/map', onmap,
                          QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)),
    n.create_subscription(LaserScan, '/scan', onscan, qos_profile_sensor_data),
    n.create_subscription(Odometry, '/odom', onodom, qos_profile_sensor_data),
    n.create_subscription(PoseWithCovarianceStamped, '/pose', lambda m: poses.append({
        'elapsed': time.monotonic()-start, 'stamp_ns': stamp(m.header.stamp),
        'x':m.pose.pose.position.x,'y':m.pose.pose.position.y,
        'yaw':yaw(m.pose.pose.orientation)}), qos_profile_sensor_data),
    n.create_subscription(Imu, '/imu/data_raw', lambda m: imus.append({
        'elapsed': time.monotonic()-start, 'wz': m.angular_velocity.z}), qos_profile_sensor_data),
    n.create_subscription(JointState, '/joint_states', lambda m: wheels.append({
        'elapsed': time.monotonic()-start, 'v': list(m.velocity),
        'p': list(m.position)}), qos_profile_sensor_data),
    n.create_subscription(DiagnosticArray, '/diagnostics', lambda m: diagnostics.extend([
        {'elapsed': time.monotonic()-start, 'name': s.name, 'message': s.message,
         'values': {v.key:v.value for v in s.values}} for s in m.status]), qos_profile_sensor_data),
    n.create_subscription(TFMessage, '/tf', ontf, qos_profile_sensor_data),
    n.create_subscription(TFMessage, '/tf_static', ontf,
                          QoSProfile(depth=20, durability=DurabilityPolicy.TRANSIENT_LOCAL)),
]

ready = False
last_checkpoint = start
while time.monotonic()-start < duration and not (out/'recording.stop').exists():
    rclpy.spin_once(n, timeout_sec=.02)
    check_pending_tf()
    if not ready and time.monotonic()-start>3 and maps and scans and diagnostics:
        chassis=[v for v in diagnostics if v['name']=='rosdemo_base/chassis']
        completed = next((r for r in reversed(scans[-10:])
                          if 'map_odom' in r and 'tf_error' not in r), None)
        if chassis and completed is not None:
            snapshot={'ready':True, 'chassis':chassis[-1],
                      'publishers':{topic:[p.node_name for p in n.get_publishers_info_by_topic(topic)]
                                    for topic in ['/cmd_vel','/map','/odom','/scan']}}
            (out/'ready.json').write_text(json.dumps(snapshot,indent=2)+'\n')
            ready=True
    if time.monotonic()-last_checkpoint>=5:
        checkpoint={'elapsed':time.monotonic()-start,'scans':len(scans),
                    'command_count':len(commands),
                    'nonzero_commands':sum(abs(c['vx'])+abs(c['wz'])>0 for c in commands),
                    'latest_command':commands[-1] if commands else None}
        (out/'checkpoint.json').write_text(json.dumps(checkpoint,indent=2)+'\n')
        last_checkpoint=time.monotonic()

accept_scans = False
flush_end = time.monotonic() + .8
while time.monotonic() < flush_end:
    rclpy.spin_once(n, timeout_sec=.02)
    check_pending_tf()

static = {}
for parent, child in [('base_footprint','base_link'),('base_link','imu_link'),
                      ('imu_link','laser'),('base_footprint','laser')]:
    try:
        static[parent+' -> '+child] = transform(parent, child, rclpy.time.Time())
    except Exception as e:
        static[parent+' -> '+child] = {'error': str(e)}

params = {}
client = n.create_client(GetParameters, '/slam_toolbox/get_parameters')
if client.wait_for_service(timeout_sec=5):
    request = GetParameters.Request()
    request.names = ['minimum_travel_heading', 'minimum_travel_distance',
                     'minimum_time_interval', 'map_update_interval',
                     'transform_timeout', 'use_sim_time']
    future = client.call_async(request)
    rclpy.spin_until_future_complete(n, future, timeout_sec=3)
    if future.done() and future.result():
        for key, value in zip(request.names, future.result().values):
            params[key] = {1:value.bool_value, 2:value.integer_value,
                           3:value.double_value, 4:value.string_value}.get(value.type)

publishers = {t: [{'name':p.node_name, 'gid':bytes(p.endpoint_gid).hex()}
                  for p in n.get_publishers_info_by_topic(t)]
              for t in ['/map','/scan','/odom','/tf','/tf_static','/cmd_vel','/pose']}
report = {'duration': time.monotonic()-start, 'maps': maps, 'scans': scans,
          'odoms': odoms, 'imus': imus, 'wheels': wheels, 'diagnostics': diagnostics,
          'slam_poses': poses,
          'commands': commands,
          'static_transforms': static, 'parameters': params, 'publishers': publishers,
          'tf_edge_message_counts': edge_counts}
(out/'capture.json').write_text(json.dumps(report,indent=2)+'\n')
np.savez_compressed(out/'capture.npz', **arrays)
print(json.dumps({'maps':len(maps),'scans':len(scans),'odoms':len(odoms),
                  'imus':len(imus),'parameters':params,'static_transforms':static,
                  'publishers':publishers,'output':str(out)},indent=2))
n.destroy_node()
rclpy.shutdown()
