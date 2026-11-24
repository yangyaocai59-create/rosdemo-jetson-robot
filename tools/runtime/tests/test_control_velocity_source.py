import threading
import time
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from runtime.control_velocity_source import RosTaskVelocitySource


def source(router):
    port=RosTaskVelocitySource.__new__(RosTaskVelocitySource)
    port.lock=threading.RLock();port.stop=threading.Event();port.router=router
    port.active=True;port.error=None;port.born=time.time_ns()-1000000
    port.endpoints={'raw':'raw-endpoint','guarded':'guarded-endpoint'};port.last={}
    return port


def test_stop_request_discards_late_observations_and_commands():
    rows=[]
    port=source(SimpleNamespace(raw=lambda *a:rows.append(a),guarded=lambda *a,**k:rows.append(a)))
    port.stop.set()
    port.observe_velocity('raw','changed-endpoint',0,linear=float('nan'),angular=0.)
    port.raw('raw-endpoint',time.time_ns())
    port.guarded('guarded-endpoint',time.time_ns(),linear=.1,angular=.2)
    assert port.last=={} and rows==[] and port.error is None


@pytest.mark.parametrize('kind',('raw','guarded'))
@pytest.mark.parametrize('reason',('LEASE_NOT_ACTIVE','SOURCE_SESSION_INVALID'))
def test_inflight_retired_submission_remains_rejected_without_new_source_fault(kind,reason):
    port=source(None)
    def deny(*args,**kwargs):
        port.stop.set()
        raise AuthorityError(reason)
    port.router=SimpleNamespace(raw=deny,guarded=deny)
    kwargs={} if kind=='raw' else dict(linear=.1,angular=.2)
    getattr(port,kind)(kind+'-endpoint',time.time_ns(),**kwargs)
    assert port.stop.is_set() and port.error is None


@pytest.mark.parametrize('stop,reason',((False,'LEASE_NOT_ACTIVE'),(True,'DDS_SOURCE_TIME_INVALID')))
def test_other_errors_are_not_hidden_by_cancellation(stop,reason):
    port=source(None)
    def deny(*args,**kwargs):
        if stop:port.stop.set()
        raise AuthorityError(reason)
    port.router=SimpleNamespace(raw=deny)
    with pytest.raises(AuthorityError,match=reason):port.raw('raw-endpoint',time.time_ns())


def test_active_samples_still_validate_endpoints_and_replay():
    port=source(None);stamp=time.time_ns()
    port.observe_velocity('raw','raw-endpoint',stamp,linear=.1,angular=0.)
    with pytest.raises(AuthorityError,match='REPLAY'):
        port.observe_velocity('raw','raw-endpoint',stamp,linear=.1,angular=0.)
    with pytest.raises(AuthorityError,match='ENDPOINT_CHANGED'):
        port.observe_velocity('raw','another-endpoint',time.time_ns(),linear=.1,angular=0.)
