#!/usr/bin/env python3
"""Independent read-only RGB-D detector; publishes no motion commands."""
from pathlib import Path
import json,time,os,threading,uuid
import cv2,numpy as np,rclpy
from rclpy.qos import qos_profile_sensor_data,QoSProfile,ReliabilityPolicy,DurabilityPolicy,HistoryPolicy
from sensor_msgs.msg import Image,CompressedImage
from std_msgs.msg import String
from yolo_trt import Detector,attach_depth,annotate
from search_policy import BOTTLE_CONFIRMATION_CONFIDENCE,SEARCH
from search_evidence_publisher import EvidencePublisher
from frame_buffer import FrameBuffer
from vision_metrics import VisionMetrics
from image_validation import image_error
import signal
signal.signal(signal.SIGINT,signal.default_int_handler)
target=os.environ.get('DETECTION_TARGET','all')
if target not in ('apple','bottle','all'):raise ValueError('DETECTION_TARGET must be apple, bottle or all')
rclpy.init();n=rclpy.create_node('rosdemo_object_detector')
n.get_logger().info('Detection target: '+target+'; no pointcloud or motion interfaces')
model=Path(__file__).resolve().parents[2]/'models/yolo11n/yolo11n_fp16.engine';detector=Detector(model)
# This marks the detector process lifetime, not the camera hardware session.
# It lets consumers avoid combining frames from two detector processes.
detector_instance_id=uuid.uuid4().hex
frames=FrameBuffer();last_pair_time=time.monotonic();last_empty=0;last_preview=0;last_target_log=0
metrics=VisionMetrics();last_health=0
health=n.create_publisher(String,'/perception/health',1)
output=n.create_publisher(String,'/perception/objects',10);image=n.create_publisher(Image,'/perception/annotated',qos_profile_sensor_data)
compressed=n.create_publisher(CompressedImage,'/perception/annotated/compressed',qos_profile_sensor_data)
evidence_qos=QoSProfile(history=HistoryPolicy.KEEP_LAST,depth=2,reliability=ReliabilityPolicy.RELIABLE,durability=DurabilityPolicy.VOLATILE)
evidence_output=n.create_publisher(Image,'/perception/evidence_color',evidence_qos)
evidence_transport=EvidencePublisher(evidence_output,clock_ns=lambda:n.get_clock().now().nanoseconds)
def receive(m,key):
 now_ns=n.get_clock().now().nanoseconds
 invalid=image_error(m,'rgb8' if key=='color' else '16UC1',now_ns)
 if invalid:
  metrics.record('rejected_'+key+'_'+invalid);return
 stamp=m.header.stamp.sec*1000000000+m.header.stamp.nanosec
 metrics.record(key,source_age_s=(now_ns-stamp)/1e9)
 frames.receive(stamp,key,m)
subs=[n.create_subscription(Image,'/camera/d455/'+topic,lambda m,k=key:receive(m,k),qos_profile_sensor_data) for key,topic in [('color','color/image_raw'),('depth','aligned_depth_to_color/image_raw')]]
def tick():
 global last_pair_time,last_empty,last_preview,last_target_log
 now=time.monotonic();pair=frames.take_latest()
 if pair is None:
  if now-last_pair_time>1 and now-last_empty>1:
   output.publish(String(data=json.dumps({'status':'stale','objects':[]})));last_empty=now
  return
 stamp,v=pair;m=v['color'];age=(n.get_clock().now().nanoseconds-stamp)/1e9
 if not 0<=age<.5:
  metrics.record('rejected_source_age')
  if now-last_empty>1:
   output.publish(String(data=json.dumps({'status':'stale','stamp_ns':stamp,'age_s':age,'objects':[]})));last_empty=now
  return
 rgb=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3)
 begin=time.monotonic();objects=detector.detect(rgb,conf=BOTTLE_CONFIRMATION_CONFIDENCE)
 if target!='all':objects=[o for o in objects if o['label']==target]
 if not frames.color_is_unambiguous(stamp):
  metrics.record('rejected_color_stamp_conflict')
  output.publish(String(data=json.dumps({'status':'stale','stamp_ns':stamp,'objects':[]})));return
 # Reception continues while TensorRT runs. A matching depth frame may have
 # arrived after selection; never substitute a nearby timestamp.
 d=frames.depth_for(stamp)
 depth_matched=(d is not None and m.width==d.width and m.height==d.height and m.header.frame_id==d.header.frame_id)
 if depth_matched:
  depth=np.frombuffer(d.data,'>u2' if d.is_bigendian else '<u2').reshape(d.height,d.step//2)[:,:d.width]
  objects=attach_depth(objects,depth)
 else:
  for obj in objects:obj.update(depth_valid_fraction=0.0,depth_z_m=None,depth_spread_m=None)
 # A conflicting late depth can arrive while attach_depth is running.
 if depth_matched and frames.depth_for(stamp) is not d:
  depth_matched=False
  metrics.record('rejected_depth_stamp_conflict')
  for obj in objects:obj.update(depth_valid_fraction=0.0,depth_z_m=None,depth_spread_m=None)
 elapsed=time.monotonic()-begin
 # Never attach depth from a different timestamp or publish an old result as fresh.
 age=(n.get_clock().now().nanoseconds-stamp)/1e9
 if not 0<=age<=1:
  metrics.record('rejected_result_age')
  output.publish(String(data=json.dumps({'status':'stale','stamp_ns':stamp,'objects':[]})));return
 msg={'status':'ok','stamp_ns':stamp,'frame_id':m.header.frame_id,'detector_instance_id':detector_instance_id,'image_width':m.width,'image_height':m.height,'inference_s':elapsed,'age_s':age,'objects':objects,'depth_matched':depth_matched,'depth_kind':'optical_axis_z_m','model':'yolo11n','motion_control':False}
 # Send the exact RGB input only when useful and subscribed. The worker has a
 # two-frame queue and does not block inference if reliable delivery is slow.
 evidence_transport.submit(m,any(o.get('label') in SEARCH['supported_targets'] for o in objects))
 output.publish(String(data=json.dumps(msg)));last_pair_time=now
 metrics.record('result',source_age_s=age,inference_s=elapsed,depth_matched=depth_matched,
                detection_count=len(objects),valid_depth_count=sum(o.get('depth_z_m') is not None for o in objects))
 # Recognition cadence is independent of the large annotated preview image.
 raw_viewers=image.get_subscription_count();jpeg_viewers=compressed.get_subscription_count()
 if (raw_viewers or jpeg_viewers) and now-last_preview>=1/3:
  a=annotate(rgb,objects)
  if raw_viewers:
   im=Image();im.header=m.header;im.height=m.height;im.width=m.width;im.encoding='rgb8';im.step=m.width*3;im.data=a.tobytes();image.publish(im)
  if jpeg_viewers:
   ok,jpg=cv2.imencode('.jpg',cv2.cvtColor(a,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,75])
   if ok:
    im=CompressedImage();im.header=m.header;im.format='rgb8; jpeg compressed bgr8';im.data=jpg.tobytes();compressed.publish(im)
  last_preview=now
 targets=[o for o in objects if o['class_id'] in (39,47)]
 if targets and now-last_target_log>=2:
  n.get_logger().info(json.dumps({'targets':targets,'inference_ms':round(elapsed*1000,1)}));last_target_log=now
# Keep TensorRT creation/execution/cleanup on this thread. ROS callbacks only
# receive into the bounded buffer on a separate executor thread.
stop_receive=threading.Event();receive_errors=[]
def spin_receive():
 try:
  while not stop_receive.is_set() and rclpy.ok():rclpy.spin_once(n,timeout_sec=.05)
 except Exception as error:
  if not stop_receive.is_set() and rclpy.ok():receive_errors.append(error)
  stop_receive.set()
receiver=threading.Thread(target=spin_receive,name='rgbd_receive')
receiver.start()
try:
 while rclpy.ok() and not stop_receive.is_set():
  started=time.monotonic();tick()
  if time.monotonic()-last_health>=1:
   data=metrics.snapshot();data['stamp_ns']=n.get_clock().now().nanoseconds;data['evidence_transport']=evidence_transport.stats()
   health.publish(String(data=json.dumps(data)));last_health=time.monotonic()
  stop_receive.wait(max(0,.1-(time.monotonic()-started)))
 if receive_errors:raise RuntimeError('RGB-D receive loop failed') from receive_errors[0]
except KeyboardInterrupt:pass
finally:
 signal.signal(signal.SIGINT,signal.SIG_IGN)
 signal.signal(signal.SIGTERM,signal.SIG_IGN)
 stop_receive.set();receiver.join()
 if not evidence_transport.close():
  n.get_logger().error('Evidence publisher did not stop; waiting before node destruction')
  evidence_transport.close(timeout_s=None)
 detector.close();n.destroy_node()
 if rclpy.ok():rclpy.shutdown()
