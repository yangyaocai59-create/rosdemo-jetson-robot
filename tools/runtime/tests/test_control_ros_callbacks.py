import json
from pathlib import Path
import sys
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from runtime.control_ros_observer import RosControlObserver


def probe():
    rows=[];faults=[]
    port=RosControlObserver.__new__(RosControlObserver)
    port.closed=False;port.safety_sequence=-1
    port.store=S(values={})
    port._observe=lambda kind,value,**kwargs:rows.append((kind,value,kwargs))
    port._fault=lambda reason:faults.append(reason)
    return port,rows,faults


@pytest.mark.parametrize('no_error',('',None))
def test_actual_supervisor_no_error_encoding_is_accepted(no_error):
    port,rows,faults=probe()
    msg=dict(status_schema_version=2,ready_error=no_error,ready_error_code='NONE',enabled=False,motion_output=True,external_navigation=True,
        control_observation=dict(schema_version=1,session='session',sequence=0,generated_monotonic_s=100.))
    port.safety(S(data=json.dumps(msg)))
    assert not faults and rows[0][1]['ready'] is True
    assert rows[0][2]['monotonic']==100.


def test_false_healthy_state_cannot_override_explicit_fault_code():
    port,rows,faults=probe();port.store.values={'safety':{}}
    msg=dict(status_schema_version=2,ready_error='',ready_error_code='BASE_FAULT',enabled=False,motion_output=True,external_navigation=True,
        control_observation=dict(schema_version=1,session='session',sequence=0,generated_monotonic_s=100.))
    port.safety(S(data=json.dumps(msg)))
    assert rows[0][1]['ready'] is False


def test_replayed_supervisor_report_and_legacy_payload_fail_closed():
    port,rows,faults=probe()
    msg=dict(status_schema_version=2,ready_error='',ready_error_code='NONE',enabled=False,motion_output=True,external_navigation=True,
        control_observation=dict(schema_version=1,session='session',sequence=0,generated_monotonic_s=100.))
    port.safety(S(data=json.dumps(msg)));port.safety(S(data=json.dumps(msg)))
    assert len(rows)==1 and faults==['CONTROL_SUPERVISOR_INVALID']
    del msg['control_observation'];port.safety(S(data=json.dumps(msg)))
    assert faults[-1]=='CONTROL_SUPERVISOR_INVALID'


def test_deployed_wheel_order_cannot_silently_use_other_joints():
    port,rows,faults=probe();port.wheel_names=('lf','lr','rf','rr')
    port.wheels(S(name=['lf','rf','lr','rr'],velocity=[0.]*4,header=S(stamp=S(sec=1,nanosec=0))))
    assert faults==['CONTROL_WHEELS_INVALID'] and not rows


def test_non_normalized_odometry_quaternion_is_rejected_before_freshness_update():
    port,rows,faults=probe()
    msg=S(header=S(frame_id='odom',stamp=S(sec=1,nanosec=0)),child_frame_id='base_footprint',
        pose=S(pose=S(position=S(x=0.,y=0.,z=0.),orientation=S(x=0.,y=0.,z=0.,w=0.))),
        twist=S(twist=S(linear=S(x=0.,y=0.,z=0.),angular=S(x=0.,y=0.,z=0.))))
    port.odom(msg)
    assert not rows and faults==['CONTROL_ODOM_INVALID']


def test_native_publication_metadata_is_forwarded_without_retiming():
    port,rows,faults=probe();publications=[];port.store.observe_publication=publications.append
    receipt=dict(schema_version=1,sequence=4,generated_monotonic_s=99.98,velocity=[0.]*6)
    value=dict(schema_version=1,ready=True,boot_id='boot',authority_generation='generation',
        publisher_endpoint='11'*24,received_monotonic_s=100.,publication=receipt)
    port.output(S(data=json.dumps(value)))
    assert not faults and publications==[receipt]
    assert rows[0][2]['monotonic']==100. and publications[0]['generated_monotonic_s']==99.98
    del value['publication'];port.output(S(data=json.dumps(value)))
    assert publications[-1] is None  # Legacy status is not zero evidence.
    port.closed=True;port.output(S(data=json.dumps(value)))
    assert len(publications)==2
