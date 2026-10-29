#!/usr/bin/python3
"""Save a paused, stationary SLAM graph, occupancy map and estimated pose."""
import argparse
import json
import math
from pathlib import Path
import time

import rclpy
from slam_toolbox.srv import SaveMap, SerializePoseGraph
from tf2_ros import Buffer, TransformListener

from exploration_monitor import Monitor


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    args.prefix = args.prefix.expanduser().resolve()
    args.evidence.mkdir(parents=True, exist_ok=True)
    args.prefix.parent.mkdir(parents=True, exist_ok=True)
    if any(args.prefix.with_suffix(s).exists() for s in ('.yaml','.pgm','.posegraph','.data')):
        raise RuntimeError('Refusing to overwrite an existing map snapshot')
    rclpy.init()
    n = Monitor(args.evidence/'save_observer.jsonl')
    buffer = Buffer()
    listener = TransformListener(buffer, n)
    result = {'prefix':str(args.prefix),'wall_s':time.time(),'estimated_pose_only':True}
    try:
        n.spin_for(4)
        assert n.state and not n.state['enabled'], 'Pause exploration before saving'
        assert n.rows.get('/joint_states') and all(abs(v)<1e-9 for v in n.rows['/joint_states'][-1]['velocity']), 'Vehicle not stationary'
        for service_type, name in ((SerializePoseGraph,'/slam_toolbox/serialize_map'),
                                   (SaveMap,'/slam_toolbox/save_map')):
            client=n.create_client(service_type,name)
            assert client.wait_for_service(timeout_sec=3), 'Unavailable '+name
            request=service_type.Request()
            if service_type is SaveMap:
                request.name.data=str(args.prefix)
            else:
                request.filename=str(args.prefix)
            future=client.call_async(request)
            rclpy.spin_until_future_complete(n,future,timeout_sec=25)
            assert future.done() and future.result() is not None, 'Unknown result '+name
            result[name]={'result':future.result().result}
            assert future.result().result==0, 'Save failed '+name
        n.spin_for(1)
        t=buffer.lookup_transform('map','base_footprint',rclpy.time.Time())
        q=t.transform.rotation;v=t.transform.translation
        result['pose']=[v.x,v.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
        result['pose_stamp_s']=t.header.stamp.sec+t.header.stamp.nanosec/1e9
        result['files']={s:args.prefix.with_suffix(s).stat().st_size for s in ('.yaml','.pgm','.posegraph','.data')}
        result['chassis']=n.latest_diagnostics.get('rosdemo_base/chassis')
        result['state']=n.state
        result['publishers']=n.summary()['publishers']
    except Exception as exc:
        result['error']=repr(exc)
        raise
    finally:
        (args.evidence/'saved_state.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2),flush=True)
        n.file.close();n.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':
    main()
