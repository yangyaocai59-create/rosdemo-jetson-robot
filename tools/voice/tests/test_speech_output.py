import fcntl
from pathlib import Path
import sys
import threading
import time
import subprocess

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS/'tasks'))
from speech_output import SpeechOutput, LOCK, is_speakable, SpeechPreempted

class Manager:
    def __init__(self):
        self.sequence = 0;self.lock = threading.RLock();self.current = {'id':'a','state':'mapping'};self.events = []
    def event_list(self, after):
        return [e for e in self.events if e['sequence'] > after]
    def event(self, code, state='mapping', text='正在建图'):
        self.sequence += 1
        self.events.append({'sequence':self.sequence,'task_id':'a','code':code,'unix_s':time.time(), 'announcement':{'text':text,'task_id':'a','task_state':state,'priority':'normal','expires_unix_s':time.time()+90}})

def make_output(manager, run):
    output = SpeechOutput(manager,threading.Lock(),enabled=True,run=run)
    output.config['device'] = 'test-device'
    output.config['echo_cooldown_s'] = 0
    return output

def test_play_only_current_task_and_final_replaces_progress():
    manager = Manager();calls=[];output=make_output(manager,lambda args,**kw:calls.append(args))
    manager.event('progress');manager.current['state']='finished';manager.event('partial','finished','部分地图已保存并返航')
    output.once()
    assert len(calls)==2 and calls[0][calls[0].index('--text')+1]=='部分地图已保存并返航'
    assert calls[1][0]=='aplay' and output.status()['last_played_sequence']==2

def test_recording_and_other_process_lock_keep_event_queued():
    manager = Manager();calls=[];output=make_output(manager,lambda args,**kw:calls.append(args));manager.event('progress')
    output.voice_lock.acquire();output.once();output.voice_lock.release()
    assert len(output.queue.pending)==1 and not calls
    with LOCK.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);output.once()
        assert len(output.queue.pending)==1 and not calls
    output.once()
    assert len(calls)==2

def test_terminal_arrives_during_synthesis_skips_old_audio():
    manager=Manager();calls=[]
    def run(args, **kw):
        calls.append(args)
        if len(calls)==1:
            manager.current['state']='finished';manager.event('success','finished','已找到目标并返航停车')
    output=make_output(manager,run);manager.event('progress');output.once()
    assert len(calls)==1
    output.once()
    assert calls[-1][0]=='aplay' and calls[-2][calls[-2].index('--text')+1]=='已找到目标并返航停车'

def test_new_terminal_supersedes_old_terminal_during_synthesis(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    manager=Manager();calls=[]
    manager.current['state']='finished'
    def run(args, **kwargs):
        calls.append(args)
        if len(calls)==1:
            manager.event('operator_stop_ack','finished','现场已确认停车')
    output=make_output(manager,run)
    manager.event('stop_unverified','finished','停车状态未确认')
    manager.events[-1]['announcement']['priority']='urgent'
    output.once()
    assert len(calls)==1  # Updated terminal state arrived before playback.
    assert output.status()['last_played_sequence'] is None
    output.once()
    assert calls[-2][calls[-2].index('--text')+1]=='现场已确认停车'
    assert calls[-1][0]=='aplay'
    assert output.status()['last_played_sequence']==2

def test_urgent_event_arriving_as_synthesis_finishes_is_played_first(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    manager=Manager();calls=[]
    def run(args,**kwargs):
        calls.append(args)
        if len(calls)==1:
            manager.event('base_fault','mapping','底盘故障')
            manager.events[-1]['announcement']['priority']='urgent'
    output=make_output(manager,run);manager.event('progress');output.once()
    assert len(calls)==1  # No stale progress audio is started.
    assert output.status()['last_played_sequence'] is None
    output.once()
    assert calls[-1][0]=='aplay'
    assert calls[-2][calls[-2].index('--text')+1]=='底盘故障'
    assert output.status()['last_played_sequence']==2

def test_busy_manager_does_not_block_preemption_or_consume_queue():
    manager=Manager();calls=[];output=make_output(manager,lambda args,**kwargs:calls.append(args))
    manager.event('progress');held=threading.Event();release=threading.Event()
    def holder():
        with manager.lock:
            held.set();release.wait(2)
    worker=threading.Thread(target=holder);worker.start();assert held.wait(1)
    try:
        started=time.monotonic();output.once()
        assert time.monotonic()-started<.7
        assert output.queue.last_sequence==0 and not calls
        assert output.should_preempt(manager.events[0])
    finally:
        release.set();worker.join(1)
    output.once();assert calls[-1][0]=='aplay'

def test_start_is_idempotent_and_never_restarts_after_close():
    manager=Manager();output=make_output(manager,lambda *a,**kw:None)
    started=threading.Event()
    def loop():started.set();output.stop_event.wait(2)
    output.loop=loop;output.start();assert started.wait(1)
    original=output.thread;output.start();assert output.thread is original
    output.close();assert not original.is_alive()
    output.start();assert output.thread is original and not original.is_alive()

def test_invalid_configuration_remains_visible_after_start(monkeypatch):
    import speech_output
    def invalid():raise ValueError('invalid audio configuration')
    monkeypatch.setattr(speech_output,'load_config',invalid)
    output=SpeechOutput(Manager(),threading.Lock(),enabled=True)
    output.start()
    assert output.status()['error_code']=='CONFIGURATION_INVALID'
    assert output.status()['worker_running'] is False

def test_past_tasks_not_replayed_and_intermediate_events_not_spoken():
    manager=Manager();manager.event('progress');calls=[];output=make_output(manager,lambda args,**kw:calls.append(args))
    manager.event('mapping');output.once()
    assert not calls and not is_speakable(manager.events[-1])

def test_return_transition_is_announced_once_from_structured_event(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    manager=Manager();calls=[];output=make_output(manager,lambda args,**kw:calls.append(args))
    manager.current['state']='returning'
    manager.event('returning','returning','正在返回本轮出发点')
    output.once();output.once()
    assert len(calls)==2
    assert calls[0][calls[0].index('--text')+1]=='正在返回本轮出发点'
    assert calls[1][0]=='aplay' and output.status()['last_played_sequence']==1

def test_failures_do_not_report_played():
    manager=Manager()
    def fail(*a,**k):raise OSError('offline')
    output=make_output(manager,fail);manager.event('progress');output.once()
    assert output.status()['last_played_sequence'] is None and output.status()['error']
    assert output.status()['error_code']=='SYNTHESIS_FAILED'

def test_playback_failure_holds_microphone_during_cooldown(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    manager=Manager();playback=threading.Event()
    def run(args,**kwargs):
        if args[0]=='aplay':
            playback.set();raise subprocess.CalledProcessError(1,args)
    output=make_output(manager,run);output.config['echo_cooldown_s']=.2
    manager.event('progress');worker=threading.Thread(target=output.once);worker.start()
    assert playback.wait(2)
    until=time.monotonic()+1
    while output.status()['phase']!='cooldown' and time.monotonic()<until:time.sleep(.005)
    assert output.status()['phase']=='cooldown'
    assert not output.voice_lock.acquire(blocking=False)
    with (tmp_path/'voice.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);assert False,'file lock released early'
        except BlockingIOError:pass
    worker.join(2);assert not worker.is_alive()
    assert output.status()['error_code']=='PLAYBACK_FAILED'
    assert output.status()['last_played_sequence'] is None

def test_output_timeout_is_distinguished_from_failure(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    for fail_at,code in [('synthesis','SYNTHESIS_TIMEOUT'),('playback','PLAYBACK_TIMEOUT')]:
        manager=Manager()
        def run(args,**kwargs):
            if (args[0]=='aplay')==(fail_at=='playback'):raise subprocess.TimeoutExpired(args,1)
        output=make_output(manager,run);manager.event('progress');output.once()
        assert output.status()['error_code']==code
        assert output.status()['audibility_verified'] is False

def test_urgent_event_preempts_progress_and_is_announced_next(tmp_path,monkeypatch):
    import speech_output
    monkeypatch.setattr(speech_output,'LOCK',tmp_path/'voice.lock')
    manager=Manager();calls=[]
    def run(args,**kwargs):
        calls.append(args)
        if args[0]=='aplay' and len(calls)==2:
            manager.current['state']='cancelling';manager.event('base_fault','cancelling','底盘故障')
            manager.events[-1]['announcement']['priority']='urgent'
            assert kwargs['preempt_check']()
            raise SpeechPreempted()
    output=make_output(manager,run);manager.event('progress');output.once()
    assert output.status()['last_played_sequence'] is None
    assert output.status()['error_code']=='PREEMPTED_BY_NEW_EVENT'
    output.once()
    assert output.status()['last_played_sequence']==2
    assert calls[-2][calls[-2].index('--text')+1]=='底盘故障'

def test_owned_child_is_terminated_on_preemption():
    manager=Manager();output=make_output(manager,lambda *a,**kw:None)
    started=time.monotonic()
    try:
        output.run_child([sys.executable,'-c','import time; time.sleep(10)'],
                         check=True,capture_output=True,timeout=5,preempt_check=lambda:True)
        assert False,'preemption should stop child'
    except SpeechPreempted:pass
    assert time.monotonic()-started<3

def test_shutdown_reports_when_worker_cannot_join_before_deadline():
    manager=Manager();output=make_output(manager,lambda *a,**kw:None)
    started=threading.Event();release=threading.Event()
    def blocked():
        started.set();release.wait(2)
    output.thread=threading.Thread(target=blocked);output.thread.start()
    try:
        assert started.wait(1)
        assert output.close(timeout=.01) is False
        assert output.status()['error_code']=='SHUTDOWN_TIMEOUT'
        assert output.status()['worker_running'] is True
    finally:
        release.set();output.thread.join(1)
    assert output.close(timeout=.01) is True

def test_no_audio_child_is_started_after_shutdown(monkeypatch):
    manager=Manager();output=make_output(manager,lambda *a,**kw:None)
    output.request_stop()
    def forbidden(*args,**kwargs):
        raise AssertionError('Popen must not be called after shutdown')
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    try:
        output.run_child(['not-a-real-player'],check=True,capture_output=True,timeout=1)
        assert False,'shutdown must prevent spawning'
    except subprocess.TimeoutExpired:pass
