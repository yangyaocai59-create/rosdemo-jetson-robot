import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
import pytest
TOOLS=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TOOLS));sys.path.insert(0,str(TOOLS/'tasks'))
from voice.interaction import AudioInterlock
from framework.authority_protocol import AuthorityError
from voice_bridge import VoiceBridge,VoiceBusy
from speech_output import SpeechOutput


def test_shared_generation_blocks_recording_after_thread_lock_released_during_cooldown():
    now=[10.];audio=AudioInterlock(clock=lambda:now[0]);calls=[]
    bridge=VoiceBridge(lambda *a,**k:calls.append(a),audio=audio)
    gen=audio.acquire('SYNTHESIZING','speech',timeout_s=10)
    audio.advance('speech',gen,timeout_s=10,cooldown_s=1)
    audio.complete('speech',gen,child_cleanup_verified=True)
    with pytest.raises(VoiceBusy):bridge.listen()
    assert not calls and not bridge.lock.locked() and not bridge.listening
    now[0]+=1.01
    bridge.run=lambda *a,**k:SimpleNamespace(returncode=0,stdout=json.dumps({'motion_submitted':False}),stderr='')
    assert bridge.listen()['motion_submitted'] is False


def test_cleanup_unknown_holds_shared_state_but_releases_presentation_locks():
    audio=AudioInterlock()
    def unknown(*a,**k):raise RuntimeError('cleanup unknown')
    bridge=VoiceBridge(unknown,audio=audio)
    with pytest.raises(RuntimeError):bridge.listen()
    assert not bridge.lock.locked() and bridge.close(timeout=.1)
    assert audio.snapshot()['state']=='ERROR'
    with pytest.raises(AuthorityError):audio.acquire('PLAYING','other',timeout_s=1)


def test_synthesis_playback_transition_has_no_idle_window_and_wrong_owner_rejected():
    audio=AudioInterlock(cooldown_s=0)
    gen=audio.acquire('SYNTHESIZING','speech',timeout_s=1)
    with pytest.raises(AuthorityError):audio.advance('other',gen,timeout_s=1)
    audio.advance('speech',gen,timeout_s=1)
    with pytest.raises(AuthorityError):audio.acquire('RECORDING','listen',timeout_s=1)
    assert not audio.complete('speech',gen,child_cleanup_verified=False)
    assert audio.snapshot()['state']=='ERROR'
    assert audio.complete('speech',gen,child_cleanup_verified=True)
    assert audio.snapshot()['state']=='IDLE'
