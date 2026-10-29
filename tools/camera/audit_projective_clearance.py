#!/usr/bin/env python3
"""Bounded static diagnostic: reads depth/TF/costmap; no publishers or services."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import time
import numpy as np
import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import Image, CameraInfo
from nav_msgs.msg import OccupancyGrid
from tf2_ros import Buffer, TransformListener, TransformException

ws=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ws/'src/rosdemo_depth_obstacles/scripts'))
from projective_clearance import decode_depth, prove_free
from depth_obstacles import rotation_matrix

parser=argparse.ArgumentParser()
parser.add_argument('--output',required=True)
parser.add_argument('--seconds',type=float,default=15.)
a=parser.parse_args()
rclpy.init();node=rclpy.create_node('projective_clearance_audit')
buffer=Buffer();listener=TransformListener(buffer,node)
latest={};rows=[];rejects={};runs={};max_runs={};last_stamp=0;last_process=0.;snapshot=None

def receive(key,msg):latest[key]=msg
q=QoSProfile(depth=1,reliability=ReliabilityPolicy.RELIABLE,durability=DurabilityPolicy.TRANSIENT_LOCAL)
subs=[node.create_subscription(Image,'/camera/d455/depth/image_rect_raw',lambda m:receive('depth',m),qos_profile_sensor_data),
      node.create_subscription(CameraInfo,'/camera/d455/depth/camera_info',lambda m:receive('info',m),qos_profile_sensor_data),
      node.create_subscription(OccupancyGrid,'/depth_preview/camera/costmap',lambda m:receive('map',m),q)]

def reject(reason):
    rejects[reason]=rejects.get(reason,0)+1
    runs.clear()

try:
    end=time.monotonic()+a.seconds
    while time.monotonic()<end:
        rclpy.spin_once(node,timeout_sec=.05)
        if not all(k in latest for k in ('depth','info','map')):continue
        msg=latest['depth'];info=latest['info'];grid=latest['map']
        stamp=Time.from_msg(msg.header.stamp)
        if stamp.nanoseconds==last_stamp or time.monotonic()-last_process<.2:continue
        last_process=time.monotonic()
        if stamp.nanoseconds<=last_stamp:
            reject('out_of_order');continue
        if last_stamp and stamp.nanoseconds-last_stamp>500000000:
            runs.clear()  # A sensor gap breaks consecutive fresh-frame proof.
        last_stamp=stamp.nanoseconds
        age=(node.get_clock().now()-stamp).nanoseconds/1e9
        if not 0<=age<=.5:
            reject('stale_depth');continue
        if (info.header.frame_id!=msg.header.frame_id or info.width!=msg.width or info.height!=msg.height
                or abs((Time.from_msg(info.header.stamp)-stamp).nanoseconds)>100000000
                or not np.allclose(np.array(info.r).reshape(3,3),np.eye(3))):
            reject('incompatible_camera_info');continue
        if grid.header.frame_id!='base_footprint':
            reject('unexpected_map_frame');continue
        ori=grid.info.origin.orientation
        if not np.allclose([ori.x,ori.y,ori.z,ori.w],[0,0,0,1]):
            reject('rotated_grid');continue
        try:
            tf=buffer.lookup_transform(msg.header.frame_id,grid.header.frame_id,stamp).transform
            rotation=rotation_matrix(tf.rotation);translation=np.array([tf.translation.x,tf.translation.y,tf.translation.z])
            depth=decode_depth(msg)
        except (TransformException,ValueError) as exc:
            reject(type(exc).__name__);continue
        cells=np.asarray(grid.data).reshape(grid.info.height,grid.info.width)
        iy,ix=np.where(cells==100);res=grid.info.resolution
        report=[]
        for xidx,yidx in zip(ix,iy):
            x=grid.info.origin.position.x+(xidx+.5)*res
            y=grid.info.origin.position.y+(yidx+.5)*res
            # Historical target ROI only, not a production obstacle filter.
            if not (.85<x<1.05 and -.15<y<.15):continue
            for zidx in range(1,10):
                low=[x-res/2,y-res/2,zidx*.05];high=[x+res/2,y+res/2,(zidx+1)*.05]
                evidence=prove_free(depth,info.p,low,high,rotation,translation)
                key=f'{int(xidx)},{int(yidx)},{zidx}'
                runs[key]=runs.get(key,0)+1 if evidence['state']=='free' else 0
                max_runs[key]=max(max_runs.get(key,0),runs[key])
                report.append(dict(cell=[float(x),float(y)],height_band=[low[2],high[2]],
                                   consecutive_free_frames=runs[key],**evidence))
        rows.append(dict(stamp_ns=stamp.nanoseconds,depth_age_s=age,voxels=report))
        snapshot=dict(depth_m=depth,projection=np.array(info.p).reshape(3,4),rotation=rotation,translation=translation)
    result=dict(mode='read_only_shadow',no_costmap_edits=True,cmd_vel_publishers=node.count_publishers('/cmd_vel'),
                frames=len(rows),rejected=rejects,max_consecutive_free_frames=max_runs,observations=rows,
                caveat='Height bands are possible occupied voxels; actual retained private voxel bits are not inspected. No motion or clearing authorization results from this audit.')
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+'\n')
    if snapshot is not None:np.savez_compressed(out.with_suffix('.npz'),**snapshot)
    print(json.dumps({k:v for k,v in result.items() if k!='observations'},indent=2))
    if rows:print(json.dumps(rows[-1],indent=2))
finally:
    node.destroy_node();rclpy.shutdown()
