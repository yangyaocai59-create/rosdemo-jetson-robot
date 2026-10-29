#!/usr/bin/env python3
"""Single static replay into an isolated Nav2 VoxelLayer; never clears real maps."""
import json,sys,time
from pathlib import Path
import numpy as np
import rclpy
from rclpy.qos import QoSProfile,ReliabilityPolicy,DurabilityPolicy,qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import PointCloud2,Image,CameraInfo
from sensor_msgs_py import point_cloud2
from nav2_msgs.msg import VoxelGrid
from std_msgs.msg import Header
from tf2_ros import Buffer,TransformListener,TransformException
ws=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ws/'src/rosdemo_depth_obstacles/scripts'))
from depth_obstacles import rotation_matrix
from projective_clearance import decode_depth,prove_free
rclpy.init();n=rclpy.create_node('voxel_state_replay');buf=Buffer();listener=TransformListener(buf,n)
q=QoSProfile(depth=1,reliability=ReliabilityPolicy.RELIABLE,durability=DurabilityPolicy.TRANSIENT_LOCAL)
latest={};rows=[];streak={};last_stamp=0;rejected={}
subs=[n.create_subscription(VoxelGrid,'/depth_preview/voxel_audit/voxel_grid',lambda m:latest.update(voxels=m),q),
 n.create_subscription(Image,'/camera/d455/depth/image_rect_raw',lambda m:latest.update(depth=m),qos_profile_sensor_data),
 n.create_subscription(CameraInfo,'/camera/d455/depth/camera_info',lambda m:latest.update(info=m),qos_profile_sensor_data),
 n.create_subscription(PointCloud2,'/perception/depth/obstacles',lambda m:latest.update(marks=m),qos_profile_sensor_data)]
pub=n.create_publisher(PointCloud2,'/depth_preview/voxel_audit/replay_marks',qos_profile_sensor_data)
points=np.load(ws/'logs/acceptance/d455_alignment_20261027/front_target/filtered_candidate.npz')['xyz_base_footprint']
# Replay only the recorded paper target region, not the surrounding room.
points=points[(points[:,0]>.85)&(points[:,0]<1.05)&(np.abs(points[:,1])<.15)]
start=time.monotonic();next_tick=start;seed_start=None
try:
 while time.monotonic()-start<25:
  rclpy.spin_once(n,timeout_sec=.02)
  now=time.monotonic()
  if now<next_tick:continue
  next_tick=now+.2
  if pub.get_subscription_count()==0:continue
  if seed_start is None:seed_start=now
  seeded=now-seed_start<2
  pub.publish(point_cloud2.create_cloud_xyz32(Header(stamp=n.get_clock().now().to_msg(),frame_id='base_footprint'),points if seeded else np.empty((0,3),dtype=np.float32)))
  if not all(k in latest for k in ('voxels','depth','info','marks')):continue
  g=latest['voxels'];d=latest['depth'];info=latest['info'];marks=latest['marks'];ts=Time.from_msg(d.header.stamp)
  if ts.nanoseconds<=last_stamp:continue
  if last_stamp and ts.nanoseconds-last_stamp>500000000:streak.clear()
  last_stamp=ts.nanoseconds
  ages=[(n.get_clock().now()-Time.from_msg(m.header.stamp)).nanoseconds/1e9 for m in (g,d,marks)]
  if (any(a<0 or a>.5 for a in ages) or g.header.frame_id!='base_footprint' or marks.header.frame_id!='base_footprint'
      or d.header.frame_id!=info.header.frame_id or d.width!=info.width or d.height!=info.height
      or abs((Time.from_msg(info.header.stamp)-ts).nanoseconds)>100000000 or not np.allclose(np.array(info.r).reshape(3,3),np.eye(3))):
   streak.clear();rejected['unsynchronized_inputs']=rejected.get('unsynchronized_inputs',0)+1;continue
  try:
   tf=buf.lookup_transform(d.header.frame_id,g.header.frame_id,ts).transform
   rotation=rotation_matrix(tf.rotation);translation=np.array([tf.translation.x,tf.translation.y,tf.translation.z]);depth=decode_depth(d)
  except (TransformException,ValueError):streak.clear();continue
  origin=np.array([g.origin.x,g.origin.y,g.origin.z]);res=np.array([g.resolutions.x,g.resolutions.y,g.resolutions.z])
  if np.any(res<=0) or len(g.data)!=g.size_x*g.size_y or g.size_z>16:raise ValueError('invalid_voxel_grid')
  xyz=point_cloud2.read_points_numpy(marks,field_names=('x','y','z'),skip_nans=True)
  occupied_now=set(map(tuple,np.floor((xyz-origin)/res).astype(int)))
  actual=[]
  for index,word in enumerate(g.data):
   marked=int(word)>>16
   if not marked:continue
   x,y=index%g.size_x,index//g.size_x
   for z in range(g.size_z):
    if not marked&(1<<z):continue
    key=(x,y,z);low=origin+np.array(key)*res;high=low+res
    proof=prove_free(depth,info.p,low,high,rotation,translation)
    if key in occupied_now:
     state='currently_observed_occupied';streak[key]=0
    elif proof['state']=='free':
     streak[key]=streak.get(key,0)+1;state='verified_free' if streak[key]>=3 else 'free_evidence_pending'
    else:
     streak[key]=0;state='historical_unverified'
    actual.append(dict(index=key,center=((low+high)/2).tolist(),state=state,depth_evidence=proof['state'],free_streak=streak[key]))
  existing={tuple(v['index']) for v in actual};streak={k:v for k,v in streak.items() if k in existing}
  rows.append(dict(seeded=seeded,stamp_ns=ts.nanoseconds,actual_marked_voxels=actual))
 out=ws/'logs/acceptance/d455_voxel_replay_20261027'
 report=dict(scope='Recorded target replay, not a snapshot of the old live map',replayed_points=len(points),frames=len(rows),rejected=rejected,cmd_vel_publishers=n.count_publishers('/cmd_vel'),costmap_edits=False,rows=rows)
 (out/'states.json').write_text(json.dumps(report,indent=2)+'\n')
 from collections import Counter
 print(json.dumps(dict(frames=len(rows),seeded_max=max((len(x['actual_marked_voxels']) for x in rows if x['seeded']),default=0),final_counts=dict(Counter(x['state'] for x in rows[-1]['actual_marked_voxels'])) if rows else {},cmd_vel_publishers=report['cmd_vel_publishers'],rejected=rejected),indent=2))
finally:n.destroy_node();rclpy.shutdown()
