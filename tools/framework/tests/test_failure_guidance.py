"""Guidance adds context but never weakens stop/cleanup or return policy."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.errors import TYPED_REASON_MESSAGES,TYPED_FAILURES
from framework.result_contract import normalize


@pytest.mark.parametrize('identity',list(TYPED_REASON_MESSAGES))
def test_known_typed_reason_is_explained_without_automatic_retry(identity):
    code,reason=identity
    result={'error':'failure','stopped_verified':True,'returned':False,
            'error_detail':{'code':code,'reason':reason,'module':TYPED_FAILURES[code][0]}}
    failure=normalize(result,'find_object')['failure']
    assert failure['code']==code and failure['reason']==reason
    assert failure['message']==TYPED_REASON_MESSAGES[identity]
    assert failure['return_allowed'] is False and failure['automatic_retry'] is False


@pytest.mark.parametrize('change',['stop','cleanup','module','reason'])
def test_explanation_does_not_override_higher_priority_uncertainty(change):
    result={'error':'failure','stopped_verified':True,'returned':False,
            'error_detail':{'code':'LOCALIZATION_OR_MAP','reason':'LOCALIZATION_SESSION_INVALID','module':'localization'}}
    if change=='stop':result['stopped_verified']=False
    if change=='cleanup':result['cleanup_errors']=[{'step':'cancel_navigation','error':'timeout'}]
    if change=='module':result['error_detail']['module']='other'
    if change=='reason':result['error_detail']['reason']='untrusted raw error'
    failure=normalize(result,'find_object')['failure']
    assert failure.get('reason')!='LOCALIZATION_SESSION_INVALID'
    if change=='stop':assert failure['code']=='STOP_UNVERIFIED'
    if change=='cleanup':assert failure['code']=='HANDOFF_UNCONFIRMED'
