#!/usr/bin/env python3
"""Save a fresh, exact-timestamp RGB-D detection. Never commands vehicle motion."""
import argparse,collections,datetime,hashlib,json,math,os,shutil,tempfile,time
from pathlib import Path
import cv2,numpy as np,rclpy
from sensor_msgs.msg import Image,CameraInfo
from std_msgs.msg import String
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from tf2_ros import Buffer,TransformListener,TransformException
from object_position import camera_point,transform_point
from search_policy import valid_object,BOTTLE_CONFIRMATION_CONFIDENCE
from framework.policy import target_name
from image_validation import image_error
from search_policy import latest_frame,detection_frame_valid

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--target',choices=['any']+json.loads(Path(__file__).with_name('class_names.json').read_text()),default='any');p.add_argument('--timeout',type=float,default=20);p.add_argument('--output-root',type=Path,default=Path.home()/'rosdemo_photos');p.add_argument('--allow-missing-depth',action='store_true',help='Save detection when distance is unavailable; never infer a distance');p.add_argument('--require-map-position',action='store_true',help='Select only fresh RGB-D samples whose exact-time map TF is already available');p.add_argument('--require-search-target',action='store_true');p.add_argument('--require-search-bottle',action='store_true',help='Use the same bottle confirmation policy as autonomous search');args=p.parse_args()
 if args.require_search_bottle and (args.target!='bottle' or args.allow_missing_depth or not args.require_map_position):p.error('Search capture requires bottle, map position and valid depth')
 strict_search=args.require_search_target or args.require_search_bottle
 if strict_search:
  target_name(args.target)
  if args.allow_missing_depth or not args.require_map_position:p.error('Search capture requires valid depth and map position')
 if not 0<args.timeout<=120:p.error('timeout must be 0–120 seconds')
 rclpy.init();node=rclpy.create_node('object_photo_capture_readonly');cache=collections.OrderedDict();info={};chosen=None
 latest_detection=[None]
 detection_after_ns=[node.get_clock().now().nanoseconds]
 tf_buffer=Buffer();tf_listener=TransformListener(tf_buffer,node)
 def put(stamp,key,msg):
  cache.setdefault(stamp,{})[key]=msg
  while len(cache)>30:cache.popitem(last=False)
 def on_image(m,k):
  if image_error(m,'rgb8' if k=='color' else '16UC1',node.get_clock().now().nanoseconds) is None:
   put(m.header.stamp.sec*10**9+m.header.stamp.nanosec,k,m)
 def on_detection(m):
  try:
   d=json.loads(m.data)
   now_ns=node.get_clock().now().nanoseconds
   if not detection_frame_valid(d):
    latest_detection[0]=None;detection_after_ns[0]=now_ns;return
   stamp=d.get('stamp_ns')
   if not isinstance(stamp,int) or stamp<detection_after_ns[0] or not 0<stamp<=now_ns or now_ns-stamp>1_000_000_000:return
   previous=latest_detection[0]
   latest_detection[0]=latest_frame([previous,d] if previous else [d],now_ns)
   put(stamp,'detection',d)
  except (ValueError,KeyError,TypeError):
   latest_detection[0]=None;detection_after_ns[0]=node.get_clock().now().nanoseconds
 subs=[node.create_subscription(Image,'/camera/d455/'+t,lambda m,k=k:on_image(m,k),qos_profile_sensor_data) for k,t in [('color','color/image_raw'),('depth','aligned_depth_to_color/image_raw')]]
 subs.append(node.create_subscription(String,'/perception/objects',on_detection,10))
 subs.append(node.create_subscription(CameraInfo,'/camera/d455/color/camera_info',lambda m:info.update(color=m),qos_profile_sensor_data))
 deadline=time.monotonic()+args.timeout
 try:
  # TF needs history on both sides of the image timestamp for interpolation;
  # buffering briefly avoids selecting a frame before the listener started.
  warmup=min(deadline,time.monotonic()+4.0)
  while time.monotonic()<warmup:
   rclpy.spin_once(node,timeout_sec=.05)
   if ('color' in info and tf_buffer.can_transform('map',info['color'].header.frame_id,Time())
       and tf_buffer.can_transform('map','base_link',Time())):break
  # Discard images acquired before TF discovery completed. Waiting for more
  # TF cannot repair an image older than the listener's earliest history.
  capture_after_ns=node.get_clock().now().nanoseconds
  while time.monotonic()<deadline and chosen is None:
   rclpy.spin_once(node,timeout_sec=.05)
   for stamp,v in reversed(list(cache.items())):
    if latest_detection[0] is None or stamp!=latest_detection[0].get('stamp_ns'):continue
    if not all(k in v for k in ['color','depth','detection']) or 'color' not in info:continue
    if stamp<capture_after_ns:continue
    age=(node.get_clock().now().nanoseconds-stamp)/1e9
    if not 0<=age<=1:continue
    rgb,depth,d=v['color'],v['depth'],v['detection'];ci=info['color']
    if rgb.encoding!='rgb8' or depth.encoding!='16UC1':continue
    if not(rgb.width==depth.width==ci.width and rgb.height==depth.height==ci.height):continue
    if not(rgb.header.frame_id==depth.header.frame_id==ci.header.frame_id==d.get('frame_id')):continue
    if args.require_map_position:
     timestamp=Time(nanoseconds=stamp)
     if not (tf_buffer.can_transform('map',rgb.header.frame_id,timestamp) and
             tf_buffer.can_transform('map','base_link',timestamp)):continue
    if strict_search:
     candidate=valid_object(d,node.get_clock().now().nanoseconds,args.target)
     targets=[candidate] if candidate is not None else []
    else:
     targets=[o for o in d['objects'] if (args.target=='any' or o.get('label')==args.target) and o.get('confidence',0)>=BOTTLE_CONFIRMATION_CONFIDENCE and (args.allow_missing_depth or (isinstance(o.get('depth_z_m'),(int,float)) and math.isfinite(o['depth_z_m']) and o['depth_z_m']>0))]
    if targets:chosen=(stamp,v,ci,max(targets,key=lambda o:o['confidence']),age);break
  if chosen is None:
   print(json.dumps({'reason':'no_qualified_frame','saved':None}))
   raise SystemExit(2)
  stamp,v,ci,target,age=chosen;m=v['color'];rgb=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3);d=v['depth'];depth=np.frombuffer(d.data,'>u2' if d.is_bigendian else '<u2').reshape(d.height,d.step//2)[:,:d.width]
  x0,y0,x1,y1=target['box_xyxy']
  near_edge=x0<=2 or y0<=2 or x1>=m.width-2 or y1>=m.height-2
  robot_pose=None;map_target_position=None;position_status='unavailable';reason=None
  try:
   if abs(Time.from_msg(ci.header.stamp).nanoseconds-stamp)>1_000_000_000:raise ValueError('camera_info_stale')
   point=camera_point(target,ci);timestamp=Time(nanoseconds=stamp)
   # Allow late-arriving TF for the same image timestamp; never use latest TF.
   until=time.monotonic()+1.0
   while True:
    try:
     tc=tf_buffer.lookup_transform('map',m.header.frame_id,timestamp)
     tb=tf_buffer.lookup_transform('map','base_link',timestamp)
     break
    except TransformException:
     if time.monotonic()>=until:raise
     rclpy.spin_once(node,timeout_sec=.05)
   mapped=transform_point(point,tc.transform);t=tb.transform.translation;q=tb.transform.rotation
   transform_point(np.zeros(3),tb.transform) # validate the pose transform
   map_target_position={'frame_id':'map','x_m':float(mapped[0]),'y_m':float(mapped[1]),'z_m':float(mapped[2]),'source':'bounding_box_center_ray_with_ROI_median_depth','approximate':True}
   robot_pose={'frame_id':'map','child_frame_id':'base_link','x_m':t.x,'y_m':t.y,'z_m':t.z,'quaternion_xyzw':[q.x,q.y,q.z,q.w]}
   position_status='estimated'
  except ValueError as exc:reason=str(exc)
  except TransformException as exc:reason='map_or_camera_tf_unavailable_at_image_time: '+str(exc)
  if args.require_map_position and position_status!='estimated':raise RuntimeError('Required map position unavailable: '+str(reason))
  bgr=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR);marked=bgr.copy();x0,y0,x1,y1=target['box_xyxy'];cv2.rectangle(marked,(x0,y0),(x1,y1),(0,255,0),2);z=target.get('depth_z_m');distance=f'Z={z:.3f}m' if isinstance(z,(int,float)) and math.isfinite(z) and z>0 else 'depth unavailable';cv2.putText(marked,f"{target['label']} {target['confidence']:.2f} {distance}",(max(0,x0),max(18,y0-6)),0,.5,(0,255,0),1)
  root=args.output_root.expanduser();root.mkdir(parents=True,exist_ok=True);temp=Path(tempfile.mkdtemp(prefix='.capture-',dir=root));final=root/(target['label'].replace(' ','_')+'_'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+str(stamp))
  try:
   for name,a in [('color.png',bgr),('detected.png',marked),('aligned_depth_mm.png',depth)]:
    if not cv2.imwrite(str(temp/name),a):raise RuntimeError('Image write failed: '+name)
   metadata={'schema_version':2,'target':target,'source_stamp_ns':stamp,'snapshot_age_s':age,'frame_id':m.header.frame_id,'depth_units':'millimetres in aligned_depth_mm.png','distance_kind':'optical-axis Z, not map distance','camera_info':{'width':ci.width,'height':ci.height,'k':list(ci.k),'d':list(ci.d),'distortion_model':ci.distortion_model},'detections':v['detection'],'robot_pose':robot_pose,'map_target_position':map_target_position,'position_status':position_status,'position_unavailable_reason':reason,'target_near_image_edge':near_edge,'note':'Approximate surface point, not object centroid or a navigation goal; depends on TF, depth and localization quality. Edge proximity may indicate a cropped detection.','files':{f.name:{'bytes':f.stat().st_size,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()} for f in temp.iterdir()}}
   (temp/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n');os.rename(temp,final)
  except Exception:
   shutil.rmtree(temp,ignore_errors=True);raise
  print(json.dumps({'saved':str(final),'target':target,'source_stamp_ns':stamp,'snapshot_age_s':age,'position_status':position_status,'position_unavailable_reason':reason,'target_near_image_edge':near_edge,'map_target_position':map_target_position},ensure_ascii=False,indent=2))
 finally:node.destroy_node();rclpy.shutdown()
if __name__=='__main__':main()
