import sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'src/rosdemo_localization_context'))
from framework.localization_epoch import LocalizationContextAuthority
from framework.authority_protocol import AuthorityError
from rosdemo_localization_context.controller import ControlledPoseChange


def test_pose_forwarding_happens_only_after_invalidation_revoke_and_stop():
    order=[]
    context=LocalizationContextAuthority('boot',revoke=lambda _:order.append('revoke'))
    def stopped(ticket):
        assert context.current()['state']=='WAITING_STOP'
        order.append('stop');return dict(stopped_verified=True,producer_quiescent=True)
    def apply(pose):
        order.append('apply');assert pose['x']==1;return {'applied':True}
    def verify(ticket,receipt):
        order.append('verify');return dict(map_bundle_digest='map',publisher_session={'gid':'endpoint'},tf_fresh=True,alignment_confirmed=True)
    proxy=ControlledPoseChange(context,stop_evidence=stopped,apply_pose=apply,verify_localization=verify)
    result=proxy.execute(dict(frame='map',x=1,y=0,yaw=0))
    assert order==['revoke','stop','apply','verify']
    assert not result['load_ack_verified']


def test_unverified_stop_never_forwards_pose():
    context=LocalizationContextAuthority('boot',revoke=lambda _:None);effects=[]
    proxy=ControlledPoseChange(context,stop_evidence=lambda _:dict(stopped_verified=None,producer_quiescent=True),
                              apply_pose=lambda p:effects.append(p),verify_localization=lambda *args:{})
    with pytest.raises(AuthorityError):proxy.execute(dict(frame='map',x=0,y=0,yaw=0))
    assert not effects and context.current()['state']=='WAITING_STOP'
