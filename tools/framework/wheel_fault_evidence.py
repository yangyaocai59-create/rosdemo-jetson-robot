"""Extract bounded, non-controlling telemetry around a reported base fault."""
import math

TOPICS=('/cmd_vel','/joint_states','/exploration/state','/diagnostics')

def build(rows_by_topic, fault_unix_s, before_s=10, after_s=2, max_rows=1000):
 if isinstance(fault_unix_s,bool) or not isinstance(fault_unix_s,(int,float)) or not math.isfinite(fault_unix_s):
  raise ValueError('invalid fault timestamp')
 selected=[];counts={topic:0 for topic in TOPICS}
 for topic in TOPICS:
  for row in rows_by_topic.get(topic,[]):
   if not isinstance(row,dict):continue
   stamp=row.get('receive_wall_s')
   if isinstance(stamp,bool) or not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or not fault_unix_s-before_s<=stamp<=fault_unix_s+after_s:continue
   if topic=='/diagnostics' and row.get('name') not in ('rosdemo_base/chassis','rosdemo_base/motor_bus','rosdemo_base/protocol'):continue
   selected.append(row);counts[topic]+=1
 selected.sort(key=lambda r:r['receive_wall_s'])
 truncated=len(selected)>max_rows
 return {'schema_version':1,'fault_observed_unix_s':fault_unix_s,'window_s':[-before_s,after_s],
         'counts_before_truncation':counts,'truncated':truncated,'samples':selected[-max_rows:],
         'wheel_targets_available':False,'wheel_target_note':'cmd_vel is a chassis command, not per-wheel setpoints',
         'physical_wheel_mapping_verified':False,'motion_submitted':False,
         'note':'Time-correlated evidence; zero feedback does not by itself prove a mechanical stall.'}
