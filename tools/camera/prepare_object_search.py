#!/usr/bin/env python3
"""Prepare bounded static-map search stations; no ROS, actions or motion."""
import argparse, copy, hashlib, json, math, queue, threading, time
from pathlib import Path
import numpy as np
from scipy.ndimage import distance_transform_edt
from preview_object_mission import load_grid, xy_cell, cell_xy, astar

def prepare_with_spin(checkpoint, snapshot, spin, *, timeout_s=30.):
    """Compute the same plan while the caller services ROS subscriptions.

    The worker receives map and pose data only, and never touches ROS. The
    calling thread remains responsible for the existing paused-state checks.

    No executor context-manager join: cancellation must not wait for a stuck
    disk/native computation. Inputs are copied; late results remain private.
    CPU planning cooperatively checks cancellation; a blocked OS read may
    outlive the timeout in a daemon thread without ROS or output-file access.
    """
    if type(timeout_s) not in (int,float) or not math.isfinite(timeout_s) or timeout_s<=0:
        raise ValueError('invalid search planning timeout')
    inputs=copy.deepcopy((checkpoint,snapshot));cancelled=threading.Event()
    result=queue.Queue(maxsize=1);deadline=time.monotonic()+timeout_s
    def check_cancelled():
        if cancelled.is_set() or time.monotonic()>=deadline:raise TimeoutError('Search plan cancelled or timed out')
    def run():
        try:result.put((True,prepare(*inputs,check_cancelled=check_cancelled)))
        except Exception as exc:result.put((False,exc))
    threading.Thread(target=run,name='search-plan',daemon=True).start()
    try:
        while True:
            check_cancelled()
            try:ok,value=result.get_nowait()
            except queue.Empty:
                spin(.05);continue
            if not ok:raise value
            return value
    finally:cancelled.set()

def environment_only(checkpoint):
    """Whitelist environment data; never import targets, last pose or progress."""
    if checkpoint.get('mode')!='rectangle':
        raise ValueError('A rectangle map checkpoint is required, not a saved search plan')
    prefix=checkpoint.get('map_prefix')
    bounds=checkpoint.get('rectangle');anchor=checkpoint.get('start_pose')
    if not isinstance(prefix,str) or not Path(prefix).is_absolute():
        raise ValueError('Absolute environment map prefix required')
    if (not isinstance(bounds,list) or len(bounds)!=4 or
        not isinstance(anchor,list) or len(anchor)!=3 or
        not all(isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v) for v in bounds+anchor) or
        bounds[0]>=bounds[1] or bounds[2]>=bounds[3]):
        raise ValueError('Invalid environment bounds/anchor')
    return {'mode':'rectangle','map_prefix':prefix,'rectangle':list(bounds),'start_pose':list(anchor)}

def prepare(checkpoint, snapshot, *, check_cancelled=lambda:None):
    check_cancelled()
    checkpoint=environment_only(checkpoint)
    free,res,origin=load_grid(checkpoint['map_prefix']+'.yaml')
    check_cancelled()
    distance=distance_transform_edt(np.pad(free,1,constant_values=False))[1:-1,1:-1]*res
    safe=free & (distance>=.45+res/math.sqrt(2))
    if checkpoint.get('mode')!='rectangle':raise ValueError('Explicit rectangle required for this preview')
    bounds=checkpoint['rectangle']; anchor=checkpoint['start_pose']
    yy,xx=np.indices(safe.shape); wx=origin[0]+(xx+.5)*res; wy=origin[1]+(yy+.5)*res
    dx=wx-anchor[0];dy=wy-anchor[1];c=math.cos(anchor[2]);s=math.sin(anchor[2])
    ax=c*dx+s*dy;ay=-s*dx+c*dy
    # Strictly stay inside the saved exploration rectangle for this search.
    safe &= (ax>=bounds[0]) & (ax<=bounds[1]) & (ay>=bounds[2]) & (ay<=bounds[3])
    start=xy_cell(*snapshot['robot_pose'][:2],origin,res)
    route=lambda a,b:astar(safe,a,b,check_cancelled=check_cancelled)
    if route(start,start) is None:raise ValueError('Start lacks required clearance or lies outside search bounds')
    if snapshot.get('return_pose') is not None:
        destination=xy_cell(*snapshot['return_pose'][:2],origin,res)
        if route(start,destination) is None:raise ValueError('Original departure is not safely reachable on this map')
    pending=[]
    # 1.5 m spaced candidates, with explicit multiple viewing headings.
    for row in range(0,safe.shape[0],max(1,round(1.5/res))):
        check_cancelled()
        for col in range(0,safe.shape[1],max(1,round(1.5/res))):
            if safe[row,col] and route(start,(row,col)) is not None:pending.append((row,col))
    current=start;stations=[];total=0.
    while pending:
        check_cancelled()
        options=[]
        for cell in pending:
            path=route(current,cell)
            if path:options.append((sum(math.dist(a,b)*res for a,b in zip(path,path[1:])),cell,path))
        if not options:break
        length,cell,path=min(options);pending.remove(cell);current=cell;total+=length
        x,y=cell_xy(*cell,origin,res)
        stations.append({'x_m':x,'y_m':y,'view_yaws_rad':[0,math.pi/2,math.pi,-math.pi/2],'static_path_m':length,'path_xy':[cell_xy(*p,origin,res) for p in path]})
    home=route(current,start)
    return {'mode':'static_search_preview','target_class':'bottle','start_pose':snapshot['robot_pose'],
        'history_policy':'fresh_search_environment_only',
        'map_prefix':checkpoint['map_prefix'],'bounds_in_original_start_frame':bounds,
        'stations':stations,'static_route_m':total,'return_path_exists':home is not None,
        'motion_enabled':False,'live_nav2_paths_checked':False,'coverage_guaranteed':False,
        'limitations':['Camera visibility and object identity not established','Live obstacles, TF freshness, safety gates and cancel/return handling required before execution','No old object coordinate used'],
        'map_sha256':hashlib.sha256(Path(checkpoint['map_prefix']+'.pgm').read_bytes()).hexdigest()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint',type=Path,required=True);p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=prepare(json.loads(a.checkpoint.read_text()),json.loads(a.snapshot.read_text()))
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='stations'},indent=2));print('stations:',len(result['stations']))
if __name__=='__main__':main()
