import sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'src/rosdemo_motion_guard'))
from framework.navigation_ingress import NavigationIngress
from framework.authority_protocol import AuthorityError,number
from rosdemo_motion_guard.source_adapter import publisher_identity


def make(**overrides):
    now=[10.];wall=[1000.];effects=[]
    parameters=dict(receipt={'task_id':'task','source_session':'source'},raw_endpoint='raw',guarded_endpoint='guard',
        submit=lambda receipt,cmd:effects.append(('submit',receipt,cmd)),
        revoke=lambda task_id,**kw:effects.append(('revoke',task_id,kw)),
        producer_quiescent=True,activated=True,clock=lambda:now[0],wall_clock=lambda:wall[0])
    parameters.update(overrides)
    return NavigationIngress(**parameters),now,wall,effects


def test_original_dds_source_age_survives_cached_guard_republication():
    ingress,now,wall,effects=make()
    now[0]+=.05;wall[0]+=.05
    ingress.raw('raw',1000_010_000_000)
    cmd=ingress.guarded('guard',1000_040_000_000,linear=.15,angular=.4)
    assert cmd['generated_monotonic_s']==pytest.approx(10.01)
    assert effects[0][0]=='submit'
    now[0]+=.2;wall[0]+=.2
    with pytest.raises(AuthorityError):ingress.guarded('guard',1000_240_000_000,linear=.15,angular=.4)
    assert effects[-1][0]=='revoke' and not ingress.snapshot()['valid']
    with pytest.raises(AuthorityError):ingress.raw('raw',1000_250_000_000)
    assert len([r for r in effects if r[0]=='submit'])==1


@pytest.mark.parametrize('kind',['old','future','replay','endpoint','wall_step'])
def test_stale_wrong_publisher_or_clock_changes_never_submit(kind):
    ingress,now,wall,effects=make();now[0]+=.1;wall[0]+=.1
    stamp=1000_100_000_000;endpoint='raw'
    if kind=='old':stamp=999_990_000_000
    elif kind=='future':stamp=1000_110_000_000
    elif kind=='replay':ingress.raw('raw',stamp)
    elif kind=='endpoint':endpoint='replaced'
    else:wall[0]+=.1
    with pytest.raises(AuthorityError):ingress.raw(endpoint,stamp)
    assert effects[-1][0]=='revoke' and all(e[0]!='submit' for e in effects)


@pytest.mark.parametrize('field',['producer_quiescent','activated'])
def test_source_cannot_authorize_itself_before_handoff(field):
    with pytest.raises(AuthorityError):make(**{field:False})


@pytest.mark.parametrize('gid',[[],[0]*24,[1]*23,[True]*24,[256]*24,'ab'*24])
def test_invalid_endpoint_identity_rejected(gid):
    with pytest.raises(ValueError):publisher_identity(gid)


def test_nonzero_real_gid_and_huge_numeric_contract():
    assert publisher_identity([0]*23+[1])=='00'*23+'01'
    with pytest.raises(ValueError):number(10**1000,'numeric packet')


def test_first_guarded_packet_can_arrive_before_raw_without_authorizing_it():
    ingress,now,wall,effects=make()
    now[0]+=.01;wall[0]+=.01
    assert ingress.guarded('guard',1000_010_000_000,linear=.15,angular=.4) is None
    assert not effects and ingress.snapshot()['valid']
    now[0]+=.01;wall[0]+=.01
    ingress.raw('raw',1000_020_000_000)
    now[0]+=.01;wall[0]+=.01
    assert ingress.guarded('guard',1000_030_000_000,linear=.15,angular=.4) is not None


@pytest.mark.parametrize('bad',['tap','session','sequence','publisher','nan','nonplanar'])
def test_ros_metadata_envelope_rejects_wrong_identity_replay_and_bad_twist(bad):
    from types import SimpleNamespace as S
    from rosdemo_motion_guard.source_adapter import RosNavigationSource
    ingress,now,wall,effects=make(raw_endpoint='00'*23+'01')
    port=RosNavigationSource.__new__(RosNavigationSource)
    import threading
    port.lock=threading.RLock();port.closed=False
    port.ingress=ingress;port.instance='tap';port.sequences={'raw':-1,'guarded':-1}
    message=S(schema_version=1,tap_instance_id='tap',source_session='source',source_kind='raw',
        source_sequence=0,publisher_gid=[0]*23+[1],source_timestamp_ns=1000_010_000_000,
        velocity=S(linear=S(x=.15,y=0.,z=0.),angular=S(x=0.,y=0.,z=.4)))
    now[0]+=.02;wall[0]+=.02
    if bad=='tap':message.tap_instance_id='old'
    elif bad=='session':message.source_session='old'
    elif bad=='sequence':port.sequences['raw']=0
    elif bad=='publisher':message.publisher_gid=[0]*23+[2]
    elif bad=='nan':message.velocity.linear.x=float('nan')
    else:message.velocity.angular.x=.1
    port.receive(message)
    assert not ingress.snapshot()['valid'] and effects[-1][0]=='revoke'
