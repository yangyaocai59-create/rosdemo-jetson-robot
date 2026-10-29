#!/usr/bin/env python3
"""Read-only comparison with the saved rectified-depth snapshot."""
import argparse,json,sys,time
from pathlib import Path
import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import Image
ws=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ws/'src/rosdemo_depth_obstacles/scripts'))
from projective_clearance import decode_depth
p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--seconds',type=float,default=12);args=p.parse_args()
old=ws/'logs/acceptance/d455_alignment_20261027'
base=np.load(old/'projective_live.npz')['depth_m']
prior=json.loads((old/'projective_live.json').read_text())['observations'][-1]['voxels']
boxes=[v['pixel_box'] for v in prior]
def metrics(frame,box):
 x0,y0,x1,y1=box;a=frame[y0:y1+1,x0:x1+1]
 finite=np.isfinite(a); valid=finite&(a>=.3)&(a<=6.)
 return dict(total=int(a.size),valid=int(valid.sum()),zero=int((a==0).sum()),above_6m=int((finite&(a>6)).sum()),other_invalid=int((~finite|((a>0)&(a<.3))).sum()))
rclpy.init();n=rclpy.create_node('lighting_depth_comparison');records=[];last=None;rejected=0
def receive(m):
 global last,rejected
 stamp=Time.from_msg(m.header.stamp);age=(n.get_clock().now()-stamp).nanoseconds/1e9
 if age<0 or age>.5 or m.header.frame_id!='camera_depth_optical_frame':rejected+=1;return
 try:d=decode_depth(m)
 except ValueError:rejected+=1;return
 if d.shape!=base.shape:rejected+=1;return
 records.append([metrics(d,b) for b in boxes]);last=d
sub=n.create_subscription(Image,'/camera/d455/depth/image_rect_raw',receive,qos_profile_sensor_data)
end=time.monotonic()+args.seconds
while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.1)
result={'note':'Previous baseline was one saved frame, new counts are median over frames. Comparable only if camera pose and scene unchanged; lighting is only one possible change.', 'frames':len(records),'rejected':rejected,'cmd_vel_publishers':n.count_publishers('/cmd_vel'),'bands':[]}
for i,v in enumerate(prior):
 result['bands'].append(dict(height_band=v['height_band'],pixel_box=boxes[i],before=metrics(base,boxes[i]),after_median={k:float(np.median([x[i][k] for x in records])) for k in ('valid','zero','above_6m','other_invalid')} if records else None))
out=Path(args.output);out.write_text(json.dumps(result,indent=2)+'\n')
if last is not None:np.savez_compressed(out.with_suffix('.npz'),depth_m=last)
print(json.dumps(result,indent=2));n.destroy_node();rclpy.shutdown()
