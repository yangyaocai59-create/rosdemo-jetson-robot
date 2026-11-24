#!/usr/bin/env python3
"""Read-only wheel/supervisor timing check; creates no control publisher."""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data,QoSProfile,DurabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'tools/camera'))
sys.path.insert(0,str(root/'src/rosdemo_auto_mapping'))
from search_cleanup import wheel_stop_evidence
from rosdemo_auto_mapping.stop_evidence import WheelStopTracker


def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--duration',type=float,default=6.)
 args=p.parse_args()
 if not 2<=args.duration<=30:raise ValueError('duration must be 2–30 seconds')
 rclpy.init();n=Node('static_stop_feedback_probe');start=time.monotonic();rows=[];source_ages=[];states=[];tracker=WheelStopTracker()
 def wheel(m):
  now=time.monotonic();source=m.header.stamp.sec*1_000_000_000+m.header.stamp.nanosec
  velocity=list(m.velocity);rows.append({'elapsed_s':now-start,'stamp':source,'velocity':velocity})
  tracker.observe(now,source,velocity)
  if source>0:source_ages.append((n.get_clock().now().nanoseconds-source)/1e9)
 def state(m):
  try:value=json.loads(m.data)
  except (ValueError,TypeError):return
  if isinstance(value,dict):states[:]=[{'enabled':value.get('enabled'),'ready_error':value.get('ready_error'),'receive_monotonic_s':time.monotonic()}]
 subs=[n.create_subscription(JointState,'/joint_states',wheel,qos_profile_sensor_data),
       n.create_subscription(String,'/exploration/state',state,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))]
 try:
  while time.monotonic()-start<args.duration:rclpy.spin_once(n,timeout_sec=.03)
  now=time.monotonic();search=wheel_stop_evidence(rows,now-start,0.);mapping=tracker.evidence(now)
  stamps=[row['elapsed_s'] for row in rows]
  latest=states[-1] if states else None
  result={'duration_s':round(now-start,3),'sample_count':len(rows),
          'receive_max_gap_s':max((b-a for a,b in zip(stamps,stamps[1:])),default=None),
          'source_age_min_s':min(source_ages,default=None),'source_age_max_s':max(source_ages,default=None),
          'all_samples_four_finite_zero':bool(rows) and all(len(r['velocity'])==4 and all(math.isfinite(v) and abs(v)<1e-6 for v in r['velocity']) for r in rows),
          'search_stop_evidence':search,'mapping_stop_evidence':mapping,
          'supervisor':({'enabled':latest['enabled'],'ready_error':latest['ready_error'],'receive_age_s':now-latest['receive_monotonic_s']} if latest else None),
          'pause_service_called':False,'motion_submitted':False,
          'note':'仅检查接收样本与静止状态，不证明物理停车或任务取消。'}
  args.output.parent.mkdir(parents=True,exist_ok=True)
  with args.output.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
  print(json.dumps(result,ensure_ascii=False))
 finally:
  n.destroy_node();rclpy.try_shutdown()


if __name__=='__main__':main()
