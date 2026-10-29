#!/usr/bin/env python3
"""Independent read-only RGB-D detector; publishes no motion commands."""
from pathlib import Path
import json,time,collections,os
import numpy as np,rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String
from yolo_trt import Detector,attach_depth,annotate
import signal
signal.signal(signal.SIGINT,signal.default_int_handler)
target=os.environ.get('DETECTION_TARGET','all')
if target not in ('apple','bottle','all'):raise ValueError('DETECTION_TARGET must be apple, bottle or all')
rclpy.init();n=rclpy.create_node('rosdemo_object_detector')
n.get_logger().info('Detection target: '+target+'; no pointcloud or motion interfaces')
model=Path(__file__).resolve().parents[2]/'models/yolo11n/yolo11n_fp16.engine';detector=Detector(model)
frames=collections.OrderedDict();last_stamp=0;last_pair_time=time.monotonic();last_empty=0;last_preview=0;last_target_log=0
output=n.create_publisher(String,'/perception/objects',10);image=n.create_publisher(Image,'/perception/annotated',qos_profile_sensor_data)
def receive(m,key):
 if m.encoding!=('rgb8' if key=='color' else '16UC1'):return
 stamp=m.header.stamp.sec*1000000000+m.header.stamp.nanosec
 frames.setdefault(stamp,{})[key]=m
 while len(frames)>20:frames.popitem(last=False)
subs=[n.create_subscription(Image,'/camera/d455/'+topic,lambda m,k=key:receive(m,k),qos_profile_sensor_data) for key,topic in [('color','color/image_raw'),('depth','aligned_depth_to_color/image_raw')]]
def tick():
 global last_stamp,last_pair_time,last_empty,last_preview,last_target_log
 now=time.monotonic();pairs=[(stamp,v) for stamp,v in frames.items() if stamp>last_stamp and 'color' in v]
 if not pairs:
  if now-last_pair_time>1 and now-last_empty>1:
   output.publish(String(data=json.dumps({'status':'stale','objects':[]})));last_empty=now
  return
 stamp,v=max(pairs);last_stamp=stamp;m=v['color'];d=v.get('depth');age=(n.get_clock().now().nanoseconds-stamp)/1e9
 if not 0<=age<.5:
  if now-last_empty>1:
   output.publish(String(data=json.dumps({'status':'stale','stamp_ns':stamp,'age_s':age,'objects':[]})));last_empty=now
  return
 depth_matched=(d is not None and m.width==d.width and m.height==d.height and m.header.frame_id==d.header.frame_id)
 rgb=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3)
 depth=None
 if depth_matched:depth=np.frombuffer(d.data,'>u2' if d.is_bigendian else '<u2').reshape(d.height,d.step//2)[:,:d.width]
 begin=time.monotonic();objects=detector.detect(rgb)
 if target!='all':objects=[o for o in objects if o['label']==target]
 if depth_matched:objects=attach_depth(objects,depth)
 else:
  for obj in objects:obj.update(depth_valid_fraction=0.0,depth_z_m=None,depth_spread_m=None)
 elapsed=time.monotonic()-begin
 # Never attach depth from a different timestamp or publish an old result as fresh.
 age=(n.get_clock().now().nanoseconds-stamp)/1e9
 if not 0<=age<=1:
  output.publish(String(data=json.dumps({'status':'stale','stamp_ns':stamp,'objects':[]})));return
 msg={'status':'ok','stamp_ns':stamp,'frame_id':m.header.frame_id,'inference_s':elapsed,'age_s':age,'objects':objects,'depth_matched':depth_matched,'depth_kind':'optical_axis_z_m','model':'yolo11n','motion_control':False}
 output.publish(String(data=json.dumps(msg)));last_pair_time=now
 # Recognition cadence is independent of the large annotated preview image.
 if image.get_subscription_count() and now-last_preview>=1/3:
  a=annotate(rgb,objects);im=Image();im.header=m.header;im.height=m.height;im.width=m.width;im.encoding='rgb8';im.step=m.width*3;im.data=a.tobytes();image.publish(im);last_preview=now
 targets=[o for o in objects if o['class_id'] in (39,47)]
 if targets and now-last_target_log>=2:
  n.get_logger().info(json.dumps({'targets':targets,'inference_ms':round(elapsed*1000,1)}));last_target_log=now
timer=n.create_timer(.1,tick)
try:rclpy.spin(n)
except KeyboardInterrupt:pass
finally:detector.close();n.destroy_node();rclpy.shutdown()
