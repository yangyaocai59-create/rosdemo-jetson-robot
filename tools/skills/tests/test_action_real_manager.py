"""Isolated candidate bridge against the real Manager, with no ROS or hardware.

The backend is only a transport shim: all admission, ownership, cancellation,
status and persistence are performed by the actual Manager implementation.
The capability override exists only here and does not enable the real server.
"""
import signal
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE/'tools/tasks'))
sys.path.insert(0, str(WORKSPACE/'src/rosdemo_skill_bridge'))
from task_manager import Conflict, Manager as RealManager
sys.path.insert(0, str(WORKSPACE/'tools/tasks/tests'))
from fake_admission_gate import FakeAdmissionGate

class Manager(RealManager):
    def __init__(self, *args, **kwargs):
        if kwargs.get("spawn", subprocess.Popen) is not subprocess.Popen:
            kwargs.setdefault("gate_factory", FakeAdmissionGate)
        super().__init__(*args, **kwargs)
from rosdemo_skill_bridge.core import LocalBackend, run_task

REQUEST = {'task':'find_bottle', 'allow_motion':True, 'request_id':'shared-request-1'}
FOREIGN_NONCE = 'B'*43


class FakeProcess:
    pid = 973542
    def __init__(self): self.signals = []
    def poll(self): return None
    def send_signal(self, signum): self.signals.append(signum)


class ManagerTransport:
    def __init__(self, manager): self.manager=manager; self.submissions=0
    def capabilities(self):
        return {'schema_version':1,'scoped_preparation_cancel':True,
                'start_deadline_monotonic':True,'local_task_owner':True,
                'ownership_bound_submission_v1':True}  # test only
    def submit(self, request):
        self.submissions+=1
        return self.manager.start(request)
    def request_status(self, request_id, owner_nonce=None):
        return (self.manager.request_status(request_id) if owner_nonce is None else
                self.manager.owned_request_status(request_id,owner_nonce))
    def cancel_preparing(self, request_id, owner_nonce):
        return self.manager.cancel_preparation(request_id,owner_nonce)
    def cancel_task(self, task_id, owner_nonce):
        return self.manager.cancel(task_id,owner_nonce)
    def status(self): return self.manager.status()


def cleanup(manager):
    if manager.log: manager.log.close()
    manager.motion_ownership.close_without_release()


def test_lost_submit_response_only_cancels_owned_task(tmp_path):
    process=FakeProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:process,preflight=lambda _: {'ready':True})
    class LostResponse(ManagerTransport):
        def submit(self, request):
            super().submit(request)
            raise TimeoutError('response lost after actual admission')
    backend=LostResponse(manager)
    try:
        value=run_task(backend,REQUEST,threading.Event(),max_seconds=.2,cancel_grace_s=.15,poll_interval=.002)
        assert backend.submissions==1 and process.signals==[signal.SIGINT]
        assert value['bridge_state']=='interrupted' and value['stopped_verified'] is None
        assert manager.current['cancel_requested'] is True
        assert manager.motion_ownership.inspect()['state']=='reserved'
        with pytest.raises(Conflict):manager.cancel(manager.current['id'],FOREIGN_NONCE)
        assert process.signals==[signal.SIGINT]
    finally: cleanup(manager)


def test_cancel_while_real_manager_preflight_is_pending_never_spawns(tmp_path):
    entered,release,cancel=threading.Event(),threading.Event(),threading.Event()
    spawned=[]
    def preflight(_):
        entered.set();assert release.wait(3);return {'ready':True}
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:spawned.append(1),preflight=preflight)
    backend=ManagerTransport(manager);results=[]
    worker=threading.Thread(target=lambda:results.append(run_task(backend,REQUEST,cancel,
                         max_seconds=.5,cancel_grace_s=.3,poll_interval=.002)))
    worker.start()
    try:
        assert entered.wait(2)
        cancel.set()
        limit=time.monotonic()+1
        while not manager.preparation_cancel.is_set() and time.monotonic()<limit:time.sleep(.002)
        assert manager.preparation_cancel.is_set()
    finally:
        release.set();worker.join(3)
    try:
        assert not worker.is_alive() and spawned==[] and backend.submissions==1
        assert results[0]['bridge_state']=='interrupted' and results[0]['stopped_verified'] is None
        assert manager.motion_ownership.inspect()['state']=='free'
    finally: cleanup(manager)


def test_competing_bridge_request_does_not_cancel_other_owner(tmp_path):
    entered,release=threading.Event(),threading.Event()
    barrier=threading.Barrier(2)
    process=FakeProcess();spawns=[]
    def preflight(_): entered.set();assert release.wait(3);return {'ready':True}
    def spawn(*a,**kw): spawns.append(1);return process
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=spawn,preflight=preflight)
    class Racing(ManagerTransport):
        def request_status(self, request_id, owner_nonce=None):
            if owner_nonce is None:
                value=super().request_status(request_id,None)
                barrier.wait(timeout=2)
                return value
            return super().request_status(request_id,owner_nonce)
    backends=[Racing(manager),Racing(manager)];cancels=[threading.Event(),threading.Event()];results=[None,None]
    def execute(i):
        results[i]=run_task(backends[i],REQUEST,cancels[i],max_seconds=.65,cancel_grace_s=.3,poll_interval=.002)
    workers=[threading.Thread(target=execute,args=(i,)) for i in range(2)]
    for worker in workers:worker.start()
    try:
        assert entered.wait(2)
        # One submission is held in real preflight, the conflicting client
        # cannot cancel it using its independently generated nonce.
        time.sleep(.08)
        assert not manager.preparation_cancel.is_set()
        assert spawns==[] and process.signals==[]
        release.set()
        limit=time.monotonic()+1
        while not spawns and time.monotonic()<limit:time.sleep(.002)
        assert spawns==[1]
        # Only the winner may have an admitted task; its own timeout requests
        # cancellation. The other candidate must never signal it.
        for worker in workers:worker.join(3)
        assert all(not worker.is_alive() for worker in workers)
        assert sum(b.submissions for b in backends)==2
        assert process.signals==[signal.SIGINT]
        assert all(r['bridge_state']=='interrupted' and r['stopped_verified'] is None for r in results)
    finally:
        release.set()
        for worker in workers:worker.join(3)
        cleanup(manager)


def test_manager_restart_after_lost_response_does_not_claim_stop_or_relaunch(tmp_path):
    process=FakeProcess();spawned=[]
    def spawn(*a,**kw):spawned.append(1);return process
    root=tmp_path/'state';photos=tmp_path/'photos';entry=tmp_path/'launcher'
    first=Manager(root,photos,entry,spawn=spawn,preflight=lambda _:{'ready':True})
    class Restarted(ManagerTransport):
        def submit(self, request):
            super().submit(request)
            self.manager.log.close();self.manager.log=None
            self.manager.motion_ownership.close_without_release()
            self.manager=Manager(root,photos,entry,spawn=lambda *a,**kw:pytest.fail('unexpected relaunch'))
            raise TimeoutError('response lost during service restart')
    backend=Restarted(first)
    try:
        result=run_task(backend,REQUEST,threading.Event(),max_seconds=.2,cancel_grace_s=.15,poll_interval=.002)
        assert spawned==[1] and backend.submissions==1 and process.signals==[]
        assert backend.manager.current['state']=='interrupted'
        assert backend.manager.motion_ownership.inspect()['state']=='reserved'
        assert result['bridge_state']=='interrupted' and result['stopped_verified'] is None
    finally:cleanup(backend.manager)


def test_local_http_transport_against_actual_server_and_manager(tmp_path):
    # Reuse the real server subprocess harness with its Manager's spawn and
    # preflight replaced by inert substitutes. This cannot contact ROS.
    sys.path.insert(0, str(WORKSPACE/'tools/tasks/tests'))
    from test_bound_submission import HTTP_CHILD
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    release=tmp_path/'release';release.touch()
    env=dict(os.environ,TEST_TASK_DIR=str(WORKSPACE/'tools/tasks'),
             TEST_ENTERED=str(tmp_path/'entered'),TEST_RELEASE=str(release),
             TEST_SIGNAL=str(tmp_path/'signal'),TEST_ONLY_ACCEPT_BOUND='1')
    proc=subprocess.Popen([sys.executable,'-c',HTTP_CHILD,'--host','127.0.0.1',
                          '--port',str(port),'--state-dir',str(tmp_path/'state')],
                         env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    class TestOnlyCapabilities(LocalBackend):
        def capabilities(self):
            result=super().capabilities()
            assert result.get('ownership_bound_submission_v1') is not True
            return dict(result,ownership_bound_submission_v1=True)
        def submit(self, payload):
            super().submit(payload)
            raise TimeoutError('simulated lost HTTP response after admission')
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/',timeout=.2):break
            except OSError:time.sleep(.03)
        backend=TestOnlyCapabilities(token_path=tmp_path/'state'/'access_token',port=port,timeout=1)
        result=run_task(backend,REQUEST,threading.Event(),max_seconds=.5,cancel_grace_s=.4,poll_interval=.005)
        assert (tmp_path/'signal').exists()
        assert result['bridge_state']=='interrupted' and result['stopped_verified'] is not True
        status=backend.status()
        assert status['motion_ownership']['state']=='reserved'
        assert status['current']['id']==result['task_id']
    finally:
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()
