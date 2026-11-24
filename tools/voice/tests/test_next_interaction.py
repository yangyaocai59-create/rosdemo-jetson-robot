import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from voice.interaction import AudioInterlock
from framework.authority_protocol import AuthorityError


def test_half_duplex_playback_blocks_recording_and_has_cooldown():
    now = [10.]; audio = AudioInterlock(clock=lambda: now[0])
    gen = audio.acquire('PLAYING', 'task', timeout_s=5)
    with pytest.raises(AuthorityError): audio.acquire('RECORDING', 'task2', timeout_s=6)
    audio.finish('task', gen)
    with pytest.raises(AuthorityError): audio.acquire('RECORDING', 'task2', timeout_s=6)
    now[0] += 1.01
    assert audio.acquire('RECORDING', 'task2', timeout_s=6) > gen


def test_timeout_does_not_release_audio_until_child_cleanup():
    now = [10.]; audio = AudioInterlock(clock=lambda: now[0])
    gen = audio.acquire('PLAYING', 'task', timeout_s=.1)
    now[0] += .11
    assert audio.snapshot()['state'] == 'ERROR'
    with pytest.raises(AuthorityError): audio.reconcile('task', gen, child_cleanup_verified=None)
    audio.reconcile('task', gen, child_cleanup_verified=True)
    assert audio.snapshot()['state'] == 'COOLDOWN'
    now[0] += 1.01
    assert audio.snapshot()['state'] == 'IDLE'


def test_old_owner_cannot_finish_new_audio():
    audio = AudioInterlock(cooldown_s=0)
    gen = audio.acquire('RECORDING', 'a', timeout_s=1)
    audio.finish('a', gen)
    next_gen = audio.acquire('RECORDING', 'a', timeout_s=1)
    with pytest.raises(AuthorityError): audio.finish('a', gen)
    audio.finish('a', next_gen)


def test_generation_and_task_scope_reject_old_announcements():
    import time
    from voice.interaction import GenerationAnnouncements
    output=GenerationAnnouncements('service',capacity=1)
    output.select_task('task')
    now=time.time()+.01
    def event(seq,kind='progress',priority='normal'):
        return dict(task_id='task',sequence=seq,unix_s=now,code=kind,
                    announcement=dict(expires_unix_s=now+30,priority=priority,task_state='running'))
    assert output.receive('old-service',[event(1)],now=now)==[]
    rows=output.receive('service',[event(1,'fault','urgent'),event(2)],now=now)
    assert len(rows)==1 and rows[0]['announcement']['priority']=='urgent'
    output.select_task('next')
    assert output.receive('service',[event(3)],now=now)==[]
