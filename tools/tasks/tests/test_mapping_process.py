"""No robot IO: exact owned-Popen cleanup and conservative result projection."""
from pathlib import Path
import select
import signal
import subprocess
import sys
from types import SimpleNamespace as S
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tasks.mapping_process import finish_mapping_child
from tasks.mapping_adapter import mapping_cleanup_errors,outcome


def test_exited_leader_with_remaining_group_is_not_signalled_or_released():
    calls=[];process=S(pid=12345,poll=lambda:0)
    result=finish_mapping_child(process,killpg=lambda pid,sig:calls.append(sig))
    assert calls==[0] and result['leader_exited'] is True
    assert result['process_group_gone'] is False and not result['cleanup_verified']
    assert result['stopped_verified'] is None
    errors=mapping_cleanup_errors({'handoff_verified':True},result)
    assert errors[0]['step']=='mapping_process_group'
    assert outcome(dict(stopped_verified=True,saved=True,returned=True,mapping_complete=True,
                        cleanup_errors=errors))['code']=='handoff_unconfirmed'


def test_leader_exit_during_wait_does_not_authorize_late_term_to_reused_group():
    calls=[];state={'code':None}
    def wait(timeout):state['code']=0;raise subprocess.TimeoutExpired('inert',timeout)
    def killpg(pid,sig):
        calls.append(sig)
        if sig==0:raise ProcessLookupError()
    process=S(pid=12345,poll=lambda:state['code'],wait=wait)
    result=finish_mapping_child(process,killpg=killpg,getpgid=lambda pid:pid)
    assert calls==[signal.SIGINT,0] and result['cleanup_verified']
    assert result['stopped_verified'] is None


def test_wrong_group_identity_never_gets_a_stop_signal():
    calls=[];process=S(pid=12345,poll=lambda:None)
    result=finish_mapping_child(process,killpg=lambda *args:calls.append(args),getpgid=lambda pid:pid+1)
    assert not calls and not result['cleanup_verified']
    assert result['reason_code']=='MAPPING_PROCESS_IDENTITY_UNVERIFIED'


def test_both_soft_stop_deadlines_preserve_unknown_without_extra_kill():
    calls=[]
    def wait(timeout):raise subprocess.TimeoutExpired('inert',timeout)
    result=finish_mapping_child(S(pid=12345,poll=lambda:None,wait=wait),
        killpg=lambda pid,sig:calls.append(sig),getpgid=lambda pid:pid)
    assert calls==[signal.SIGINT,signal.SIGTERM,0]
    assert result['leader_exited'] is False and result['process_group_gone'] is False
    assert not result['cleanup_verified'] and result['stopped_verified'] is None


def test_failed_group_probe_is_unknown():
    def denied(pid,sig):raise PermissionError()
    result=finish_mapping_child(S(pid=12345,poll=lambda:0),killpg=denied)
    assert result['process_group_gone'] is None and not result['cleanup_verified']


@pytest.mark.parametrize('budget',[True,0,-1,float('nan')])
def test_invalid_wait_budget_is_rejected_before_process_io(budget):
    with pytest.raises(ValueError):finish_mapping_child(None,interrupt_timeout_s=budget)


def test_no_child_is_not_a_fabricated_wheel_stop():
    result=finish_mapping_child(None)
    assert result['created'] is False and result['cleanup_verified'] is True
    assert result['stopped_verified'] is None and result['leader_exited'] is None


def test_real_inert_group_ignoring_interrupt_is_terminated_and_reaped():
    process=subprocess.Popen([sys.executable,'-I','-c',
        'import signal,time;signal.signal(signal.SIGINT,signal.SIG_IGN);print("ready",flush=True);time.sleep(10)'],
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    try:
        assert select.select([process.stdout],[],[],2)[0] and process.stdout.readline().strip()==b'ready'
        result=finish_mapping_child(process,interrupt_timeout_s=.03,terminate_timeout_s=.5)
        assert result['cleanup_verified'] and result['leader_exited'] and result['process_group_gone']
        assert result['signals_sent']==[int(signal.SIGINT),int(signal.SIGTERM)]
        assert result['stopped_verified'] is None
    finally:
        if process.poll() is None:process.kill()
        process.wait(timeout=2);process.stdout.close()
