#!/usr/bin/env python3
"""Prepare bounded static-map search stations; no ROS, actions or motion."""
import argparse, hashlib, json, math
from pathlib import Path
import numpy as np
from scipy.ndimage import distance_transform_edt
from preview_object_mission import load_grid, xy_cell, cell_xy, astar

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

def prepare(checkpoint, snapshot):
    checkpoint=environment_only(checkpoint)
    free,res,origin=load_grid(checkpoint['map_prefix']+'.yaml')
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
    if astar(safe,start,start) is None:raise ValueError('Start lacks required clearance or lies outside search bounds')
    if snapshot.get('return_pose') is not None:
        destination=xy_cell(*snapshot['return_pose'][:2],origin,res)
        if astar(safe,start,destination) is None:raise ValueError('Original departure is not safely reachable on this map')
    pending=[]
    # 1.5 m spaced candidates, with explicit multiple viewing headings.
    for row in range(0,safe.shape[0],max(1,round(1.5/res))):
        for col in range(0,safe.shape[1],max(1,round(1.5/res))):
            if safe[row,col] and astar(safe,start,(row,col)) is not None:pending.append((row,col))
    current=start;stations=[];total=0.
    while pending:
        options=[]
        for cell in pending:
            path=astar(safe,current,cell)
            if path:options.append((sum(math.dist(a,b)*res for a,b in zip(path,path[1:])),cell,path))
        if not options:break
        length,cell,path=min(options);pending.remove(cell);current=cell;total+=length
        x,y=cell_xy(*cell,origin,res)
        stations.append({'x_m':x,'y_m':y,'view_yaws_rad':[0,math.pi/2,math.pi,-math.pi/2],'static_path_m':length,'path_xy':[cell_xy(*p,origin,res) for p in path]})
    home=astar(safe,current,start)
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
