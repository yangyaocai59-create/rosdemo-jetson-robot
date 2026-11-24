"""Associate a terminal navigation failure with nearby recorded base faults.

Reporting only: never sends commands, changes recovery policy, or infers a
wheel-level cause. Timestamps are receiver wall times from the same monitor.
"""
import math


def nearby_base_fault(navigation_result, rows, window_s=2.0):
    if not isinstance(navigation_result,dict):return None
    if navigation_result.get('status') not in (5,6):return None
    when=navigation_result.get('observed_unix_s')
    if isinstance(when,bool) or not isinstance(when,(int,float)) or not math.isfinite(when):return None
    matches=[]
    for row in rows:
        if not isinstance(row,dict):continue
        stamp=row.get('receive_wall_s')
        if isinstance(stamp,bool) or not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or abs(stamp-when)>window_s:continue
        source=None;name=None
        if row.get('topic')=='/diagnostics' and row.get('name')=='rosdemo_base/chassis':
            values=row.get('values')
            if not isinstance(values,dict):continue
            state=values.get('runtime_state_name')
            fault=values.get('runtime_fault_name')
            if state!='FAULT' or not isinstance(fault,str) or fault in ('','NONE'):continue
            source='chassis_diagnostic';name=fault
        elif row.get('topic')=='/exploration/state' and row.get('status_schema_version')==2 and row.get('ready_error_code')=='BASE_FAULT':
            message=row.get('ready_error')
            if not isinstance(message,str) or not message:continue
            source='supervisor_state';name=message
        if source:
            matches.append((0 if source=='chassis_diagnostic' else 1,abs(stamp-when),{
                'source':source,'name':name[:160],'received_unix_s':stamp,
                'navigation_observed_unix_s':when,'relation':'nearby_in_time_not_proven_cause',
            }))
    return min(matches,key=lambda x:(x[0],x[1]))[2] if matches else None
