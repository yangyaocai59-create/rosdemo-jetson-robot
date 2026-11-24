#!/usr/bin/env python3
"""Offline static-map candidate review; never connects to ROS or drives a robot."""
import argparse,heapq,json,math
from pathlib import Path
import cv2
import numpy as np
import yaml
from scipy.ndimage import distance_transform_edt


def load_grid(path):
    path=Path(path).resolve(); c=yaml.safe_load(path.read_text())
    if c.get('mode','trinary')!='trinary' or c.get('negate',0)!=0 or abs(c['origin'][2])>1e-9:
        raise ValueError('only unrotated trinary non-negated maps supported')
    image_path=(path.parent/c['image']).resolve(); image=cv2.imread(str(image_path),cv2.IMREAD_GRAYSCALE)
    if image is None:raise ValueError('map image missing')
    occ=(255-image.astype(float))/255.;free=np.flipud(occ < float(c['free_thresh']))
    resolution=float(c['resolution']);origin=c['origin'][:2]
    if not math.isfinite(resolution) or resolution<=0:raise ValueError('invalid map resolution')
    return free,resolution,origin


def xy_cell(x,y,origin,res):return (math.floor((y-origin[1])/res),math.floor((x-origin[0])/res))

def cell_xy(r,c,origin,res):return (origin[0]+(c+.5)*res,origin[1]+(r+.5)*res)

def astar(safe,start,goal,*,check_cancelled=lambda:None):
    check_cancelled()
    h,w=safe.shape
    valid=lambda p:0<=p[0]<h and 0<=p[1]<w and safe[p]
    if not valid(start) or not valid(goal):return None
    todo=[(0.,0.,start)];cost={start:0.};parents={}
    iterations=0
    while todo:
        if iterations%128==0:check_cancelled()
        iterations+=1
        _,g,p=heapq.heappop(todo)
        if g>cost[p]+1e-9:continue
        if p==goal:
            path=[p]
            while p in parents:p=parents[p];path.append(p)
            return list(reversed(path))
        for dr,dc in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
            q=(p[0]+dr,p[1]+dc)
            if not valid(q) or (dr and dc and (not valid((p[0]+dr,p[1])) or not valid((p[0],p[1]+dc)))):continue
            ng=g+math.hypot(dr,dc)
            if ng>=cost.get(q,float('inf')):continue
            cost[q]=ng;parents[q]=p;heapq.heappush(todo,(ng+math.hypot(goal[0]-q[0],goal[1]-q[1]),ng,q))
    return None


def candidates(free,res,origin,robot,target,clearance=.45,standoff=.8):
    if not all(math.isfinite(x) for x in (*robot,*target,clearance,standoff)) or clearance<.45 or standoff<.65:
        raise ValueError('invalid input or unsafe minimum clearance/standoff')
    # Treat unknown/outside as occupied. Add half a grid diagonal to the radius.
    distance=distance_transform_edt(np.pad(free,1,constant_values=False))[1:-1,1:-1]*res
    safe=free & (distance>=clearance+res/math.sqrt(2))
    start=xy_cell(*robot,origin,res)
    if not (0<=start[0]<safe.shape[0] and 0<=start[1]<safe.shape[1] and safe[start]):
        return [],'robot_pose_outside_known_free_clearance'
    found=[]
    for angle in np.linspace(-math.pi,math.pi,24,endpoint=False):
        x=target[0]+standoff*math.cos(angle);y=target[1]+standoff*math.sin(angle)
        cell=xy_cell(x,y,origin,res)
        if not (0<=cell[0]<safe.shape[0] and 0<=cell[1]<safe.shape[1] and safe[cell]):continue
        # Static map line of sight only; depth and objects missed by lidar need
        # independent observation. Ignore last 10 cm at the target surface.
        clear=True;d=math.hypot(target[0]-x,target[1]-y)
        for u in np.arange(0,max(0,d-.1),res/2):
            ray=xy_cell(x+(target[0]-x)*u/d,y+(target[1]-y)*u/d,origin,res)
            if not (0<=ray[0]<free.shape[0] and 0<=ray[1]<free.shape[1] and free[ray]):clear=False;break
        if not clear:continue
        path=astar(safe,start,cell)
        if path is None:continue
        length=sum(math.hypot(b[0]-a[0],b[1]-a[1])*res for a,b in zip(path,path[1:]))
        found.append({'x_m':x,'y_m':y,'yaw_rad':math.atan2(target[1]-y,target[0]-x),
                      'standoff_m':d,'static_clearance_m':float(distance[cell]),'static_path_length_m':length})
    found.sort(key=lambda c:c['static_path_length_m'])
    return found,'candidates_found' if found else 'no_safe_candidate_found'


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--capture',type=Path,required=True);p.add_argument('--map',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    meta=json.loads(args.capture.read_text());pos=meta.get('map_target_position');robot=meta.get('robot_pose')
    if meta.get('position_status')!='estimated' or not pos or not robot or pos['frame_id']!='map' or robot['frame_id']!='map':raise ValueError('Capture lacks an estimated map position and pose')
    free,res,origin=load_grid(args.map)
    result,reason=candidates(free,res,origin,[robot['x_m'],robot['y_m']],[pos['x_m'],pos['y_m']])
    doc={'mode':'offline_static_candidate_review','reason':reason,'capture':str(args.capture.resolve()),'map':str(args.map.resolve()),'snapshot_timestamp_ns':meta['source_stamp_ns'],'target':meta['target']['label'],'target_position':pos,'recorded_robot_pose':robot,'candidates':result[:5], 'motion_enabled':False,'nav2_plan_checked':False,'dynamic_obstacles_checked':False,'return_path_checked':False,'requires_fresh_live_target_and_localization':True,'warning':'Old image and static map only; not a navigation goal or clearance certification. Use live costmaps, target re-identification, lidar safety checks and Nav2 path validation before any motion.'}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(doc,indent=2)+'\n');print(json.dumps(doc,indent=2))
if __name__=='__main__':main()
