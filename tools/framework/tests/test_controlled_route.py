from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'src/rosdemo_motion_guard'))
sys.path.insert(0,str(ROOT/'tools'))
from rosdemo_motion_guard.routing import lease_route,navigation_source_route
from rosdemo_motion_guard.node import validate_output,validate_controlled_bootstrap
from framework.motion_authority import MotionAuthority


def route(**kw):
    args=dict(enable_motion=False,socket_path='/private/authority.sock',authority_generation='generation',boot_id='boot')
    args.update(kw);return lease_route(**args)


def bootstrap(**kw):
    value=dict(schema_version=1,authority_generation='generation',boot_id='boot',
        deployment='controlled_runtime_candidate',state='BOOT_LOCKED',context_digest=None,sampled_monotonic_s=10.)
    value.update(kw);return value


def check(value):return validate_controlled_bootstrap(value,authority_generation='generation',boot_id='boot',now=10.05)


def test_new_route_keeps_scan_guard_before_single_final_authority_and_default_preview_is_isolated():
    r=route()
    assert r['scan_output']=='/navigation/cmd_vel_scan_guarded'
    assert r['final_output']=='/test/foundation/cmd_vel' and r['executable']=='lease_guard_preview'
    r=route(enable_motion=True)
    assert r['final_output']=='/cmd_vel' and r['executable']=='lease_guard_controlled'
    assert r['scan_output']!=r['final_output'] and r['node_name']=='foundation_lease_guard'


def test_separate_navigation_owner_has_no_final_output_or_authority_credentials():
    value=navigation_source_route(enable_motion=False)
    assert value==dict(scan_output=route()['scan_output'],final_output=None,
                       final_output_owned=False,motion_authorized=False)


@pytest.mark.parametrize('value',[True,0,1,None,'false','true'])
def test_navigation_source_cannot_enable_or_coerce_motion(value):
    with pytest.raises(ValueError):navigation_source_route(enable_motion=value)


@pytest.mark.parametrize('value',['/cmd_vel','cmd_vel','/navigation/cmd_vel_preview'])
def test_preview_cannot_be_opted_into_real_motion_by_topic(value):
    with pytest.raises(ValueError):validate_output(value)


def test_controlled_output_name_cannot_bypass_final_route():
    assert validate_output('/cmd_vel',controlled=True)=='/cmd_vel'
    with pytest.raises(ValueError):validate_output('/other',controlled=True)


@pytest.mark.parametrize('changes',[{'state':'ACTIVE'},{'state':'RESERVED'},{'state':'DRAINING'},
    {'context_digest':'old-owner'},{'deployment':'isolated_software_only'},{'schema_version':True},
    {'authority_generation':'old'},{'boot_id':'old'},{'sampled_monotonic_s':9.},
    {'sampled_monotonic_s':float('nan')},{'sampled_monotonic_s':True}])
def test_controlled_guard_cannot_adopt_old_active_or_ambiguous_authority(changes):
    with pytest.raises(ValueError):check(bootstrap(**changes))


def test_only_explicit_candidate_authority_can_bootstrap_real_adapter():
    assert check(bootstrap())
    a=MotionAuthority('robot','boot')
    assert a.snapshot()['deployment']=='isolated_software_only'
    a=MotionAuthority('robot','boot',deployment='controlled_runtime_candidate')
    assert a.snapshot()['state']=='BOOT_LOCKED'


@pytest.mark.parametrize('changes',[{'enable_motion':'true'},{'authority_generation':''},{'boot_id':True},
    {'socket_path':'relative/authority.sock'},{'socket_path':'/private/../authority.sock'},
    {'socket_path':'/private/other.sock'},{'socket_path':'/private//authority.sock'}])
def test_incomplete_or_invalid_route_configuration_refuses_before_launch(changes):
    with pytest.raises(ValueError):route(**changes)
