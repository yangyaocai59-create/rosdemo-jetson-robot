"""Owned audio exit proof; fake Popen ports, no audio or hardware."""
import signal
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tasks'))
import owned_audio_process as cleanup


class Child:
    pid=12345
    def __init__(self,returncode=None):self.returncode=returncode;self.calls=[]
    def communicate(self,timeout):
        self.calls.append('reap');self.returncode=-15
        return b'',b''


def test_group_signals_precede_reap_and_exit_is_separately_checked(monkeypatch):
    child=Child();events=child.calls
    monkeypatch.setattr(cleanup.os,'getpgid',lambda pid:pid)
    monkeypatch.setattr(cleanup.os,'killpg',lambda pid,sig:events.append(sig))
    monkeypatch.setattr(cleanup.time,'sleep',lambda seconds:events.append('grace'))
    monkeypatch.setattr(cleanup,'group_gone',lambda pid:events.append('checked') or True)
    cleanup.terminate_and_reap(child)
    assert events==[signal.SIGTERM,'grace',signal.SIGKILL,'reap','checked']


def test_reaped_leader_with_survivors_never_signals_potentially_reused_group(monkeypatch):
    child=Child(returncode=0)
    monkeypatch.setattr(cleanup.os,'killpg',lambda *a:pytest.fail('signal after reap'))
    monkeypatch.setattr(cleanup,'group_gone',lambda pid:False)
    with pytest.raises(subprocess.SubprocessError,match='cleanup unconfirmed'):
        cleanup.terminate_and_reap(child)
    assert not child.calls


def test_signal_success_does_not_prove_group_cleanup(monkeypatch):
    child=Child();clock=[0.]
    monkeypatch.setattr(cleanup.os,'getpgid',lambda pid:pid)
    monkeypatch.setattr(cleanup.os,'killpg',lambda *a:None)
    monkeypatch.setattr(cleanup,'group_gone',lambda pid:False)
    monkeypatch.setattr(cleanup.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(cleanup.time,'sleep',lambda dt:clock.__setitem__(0,clock[0]+dt))
    with pytest.raises(subprocess.SubprocessError,match='cleanup unconfirmed'):
        cleanup.terminate_and_reap(child)
    assert child.calls==['reap'] and clock[0]<1.8


def test_wrong_group_identity_is_never_signalled(monkeypatch):
    monkeypatch.setattr(cleanup.os,'getpgid',lambda pid:pid+1)
    monkeypatch.setattr(cleanup.os,'killpg',lambda *a:pytest.fail('wrong process group'))
    with pytest.raises(subprocess.SubprocessError,match='identity unconfirmed'):
        cleanup.terminate_and_reap(Child())


@pytest.mark.parametrize('mode',['recording','speech'])
def test_cleanup_failure_never_claims_audio_released(monkeypatch,mode):
    import threading
    import voice_bridge
    import speech_output

    # The cleanup helper has already disposed the original inert child, but
    # its independent descendant probe is inconclusive. Both callers must
    # retain UNKNOWN instead of assigning cleanup=True after any exception.
    def uncertain(child):
        cleanup.terminate_and_reap(child,grace_s=0)
        raise subprocess.SubprocessError('audio process group cleanup unconfirmed')
    command=[sys.executable,'-B','-c','import time; time.sleep(10)']
    if mode=='recording':
        monkeypatch.setattr(voice_bridge,'terminate_and_reap',uncertain)
        bridge=voice_bridge.VoiceBridge()
        bridge.run=lambda *a,**kw:bridge._run_owned(command,capture_output=True,text=True,timeout=.01)
        with pytest.raises(subprocess.SubprocessError):bridge.listen()
        assert bridge._audio_cleanup_verified is False
        assert bridge.audio.snapshot()['state']=='ERROR'
        assert not bridge.lock.locked()
    else:
        monkeypatch.setattr(speech_output,'terminate_and_reap',uncertain)
        class Manager:sequence=0
        output=speech_output.SpeechOutput(Manager(),threading.Lock())
        with pytest.raises(subprocess.SubprocessError):
            output.run_child(command,check=True,capture_output=True,timeout=.01)
        assert output._audio_cleanup_verified is False
