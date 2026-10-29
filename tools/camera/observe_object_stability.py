import json,time,sys,collections
from pathlib import Path
import numpy as np,rclpy
from rclpy.time import Time
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo
from std_msgs.msg import String
from tf2_ros import Buffer,TransformListener,TransformException
sys.path.insert(0,'/home/jetson/rosdemo_jetson_ws/tools/camera')
from object_position import camera_point,transform_point
rclpy.init();n=rclpy.create_node('object_stability_observer');buf=Buffer();listener=TransformListener(buf,n); latest={};pending=collections.deque(maxlen=20);samples=[];counts=collections.Counter()
def receive(msg):
 try:pending.append(json.loads(msg.data))
 except ValueError:counts['invalid_json']+=1
subs=[n.create_subscription(String,'/perception/objects',receive,10),n.create_subscription(CameraInfo,'/camera/d455/color/camera_info',lambda m:latest.update(info=m),qos_profile_sensor_data)]
end=time.monotonic()+10
while time.monotonic()<end:
 rclpy.spin_once(n,timeout_sec=.05)
 if not pending or 'info' not in latest:continue
 d=pending[0];stamp=d.get('stamp_ns',0);now=n.get_clock().now().nanoseconds
 if now-stamp>800_000_000:pending.popleft();counts['stale']+=1;continue
 if d.get('status')!='ok':pending.popleft();counts['no_detection']+=1;continue
 objects=[o for o in d.get('objects',[]) if o.get('label')=='bottle' and o.get('depth_z_m') is not None]
 if not objects:pending.popleft();counts['no_usable_bottle']+=1;continue
 ci=latest['info']
 if ci.header.frame_id!=d['frame_id'] or abs(Time.from_msg(ci.header.stamp).nanoseconds-stamp)>1_000_000_000:pending.popleft();counts['info_mismatch']+=1;continue
 try:
  tf=buf.lookup_transform('map',d['frame_id'],Time(nanoseconds=stamp))
  o=max(objects,key=lambda x:x['confidence']);point=transform_point(camera_point(o,ci),tf.transform)
 except TransformException:continue
 except ValueError:pending.popleft();counts['invalid']+=1;continue
 samples.append({'stamp_ns':stamp,'xyz_m':point.tolist(),'depth_z_m':o['depth_z_m'],'box':o['box_xyxy'],'confidence':o['confidence']});pending.popleft()
out={'samples':samples,'counts':dict(counts),'cmd_vel_publishers':n.count_publishers('/cmd_vel'),'interpretation':'No target tracking; estimate spread only meaningful if the same target and robot remain fixed.'}
if samples:
 a=np.array([x['xyz_m'] for x in samples]);out['summary']={'count':len(samples),'span_s':(samples[-1]['stamp_ns']-samples[0]['stamp_ns'])/1e9,'axis_range_m':(a.max(axis=0)-a.min(axis=0)).tolist(),'median_xyz_m':np.median(a,axis=0).tolist()}
Path('/home/jetson/rosdemo_jetson_ws/logs/acceptance/objects_20261027/position_stability.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps({k:v for k,v in out.items() if k!='samples'},indent=2));n.destroy_node();rclpy.shutdown()
