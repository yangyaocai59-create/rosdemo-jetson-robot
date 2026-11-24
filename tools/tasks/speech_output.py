"""Optional, local task announcements. Independent of robot-control decisions."""
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from framework.announcements import Queue
from voice.tts import load_config
from owned_audio_process import terminate_and_reap,group_gone
from voice.interaction import AudioInterlock
from framework.authority_protocol import AuthorityError

ROOT = Path(__file__).resolve().parents[2]
LOCK = Path('/tmp') / f'rosdemo-voice-{os.getuid()}.lock'

def is_speakable(event):
    # Use the task manager's own text, including its verified terminal outcome.
    # Intermediate phase changes are left to the UI; progress is emitted every 60 s.
    code = event.get('code')
    state = event.get('announcement', {}).get('task_state')
    return bool(event.get('task_id') and (event.get('announcement',{}).get('priority')=='urgent' or code in ('task_started', 'progress', 'returning', 'status_stale', 'stop_unverified', 'safety_stop') or state in ('finished', 'interrupted')))

class SpeechPreempted(Exception):
    """The owned child was stopped for a newer, higher-priority event."""

class SpeechOutput:
    def __init__(self, manager, voice_lock, enabled=False, run=None, *, audio=None):
        self.manager = manager
        self.voice_lock = voice_lock
        self.audio = audio or AudioInterlock()
        self._audio_cleanup_verified = False
        self.enabled = enabled
        self.run = run or self.run_child
        self.queue = Queue()
        self.queue.last_sequence = manager.sequence  # never replay a past session
        self.stop_event = threading.Event()
        self.state_lock = threading.Lock()
        self.error = None
        self.error_code = None
        self.phase = 'idle'
        self.last_played_sequence = None
        self.thread = None
        try:
            self.config = load_config()
        except (OSError, ValueError, KeyError) as exc:
            self.config = None
            self.error = str(exc)
            self.error_code = 'CONFIGURATION_INVALID'

    def status(self):
        with self.state_lock:
            c = self.config or {}
            return {'enabled': self.enabled, 'configured': bool(c.get('device')), 'worker_running': bool(self.thread and self.thread.is_alive()), 'phase':self.phase,'last_played_sequence': self.last_played_sequence, 'error': self.error,'error_code':self.error_code,'audibility_verified':False, 'microphone_interlock': 'generation_and_shared_lock', 'audio_state': self.audio.snapshot(), 'automatic_motion': False}

    def start(self):
        with self.state_lock:
            if not self.enabled or self.stop_event.is_set() or (self.thread and self.thread.is_alive()):
                return
            if self.config is None:
                # Preserve the actionable configuration error from load_config.
                return
            if not self.config['device']:
                self.error = '未配置扬声器 ALSA 设备，自动播报未启动';self.error_code='DEVICE_NOT_CONFIGURED'
                return
            self.thread = threading.Thread(target=self.loop, name='task-speech', daemon=True)
            self.thread.start()

    def run_child(self, command, *, check, capture_output, timeout, env=None, preempt_check=None):
        self._audio_cleanup_verified = True  # no child until successful Popen
        if self.stop_event.is_set():
            raise subprocess.TimeoutExpired(command, timeout)
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, stdin=subprocess.DEVNULL, start_new_session=True) as child:
            self._audio_cleanup_verified = False
            deadline = time.monotonic() + timeout
            while True:
                try:
                    out, err = child.communicate(timeout=min(.2, max(.01, deadline-time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    if self.stop_event.is_set() or time.monotonic() >= deadline:
                        terminate_and_reap(child)
                        self._audio_cleanup_verified = True
                        raise subprocess.TimeoutExpired(command, timeout)
                    try:preempt=bool(preempt_check and preempt_check())
                    except Exception:
                        terminate_and_reap(child)
                        self._audio_cleanup_verified = True
                        raise
                    if preempt:
                        terminate_and_reap(child)
                        self._audio_cleanup_verified = True
                        raise SpeechPreempted()
            self._audio_cleanup_verified = group_gone(child.pid)
            if not self._audio_cleanup_verified:
                raise subprocess.SubprocessError('audio process group cleanup unconfirmed')
            if child.returncode and check:
                raise subprocess.CalledProcessError(child.returncode, command, output=out, stderr=err)
            return subprocess.CompletedProcess(command, child.returncode, out, err)

    def still_current(self, event):
        # Do not play an old progress update after completion, cancellation, or a new task.
        # A busy task manager is not proof that a stale message is still valid.
        if not self.manager.lock.acquire(timeout=.15):return False
        try:
            task = self.manager.current or {}
            if task.get('id') != event.get('task_id'):
                return False
            recovery=getattr(self.manager,'recovery_error',None)
            final_event=event.get('announcement',{}).get('task_state') in ('finished','interrupted')
            if isinstance(recovery,dict) and final_event:
                required_flag={'TASK_TERMINAL_WRITE_UNCERTAIN':'terminal_record_unconfirmed',
                               'TASK_RECOVERY_WRITE_UNCERTAIN':'recovery_record_unconfirmed'}.get(recovery.get('code'))
                if required_flag and event.get(required_flag) is not True:return False
            final = task.get('state') in ('finished', 'interrupted', 'cancelling')
            event_final = event.get('announcement', {}).get('task_state') in ('finished', 'interrupted')
            cancelling_urgent=task.get('state')=='cancelling' and event.get('announcement',{}).get('priority')=='urgent'
            return not final or event_final or cancelling_urgent
        finally:self.manager.lock.release()

    def collect(self):
        # Feed all events into Queue so terminal events invalidate queued progress.
        # Bound lock wait so a slow readiness check cannot block stop/preemption.
        if not self.manager.lock.acquire(timeout=.15):return False
        try:
            events = self.manager.event_list(self.queue.last_sequence)
            self.queue.receive(events)
            # A terminal may already be cached or in synthesis when storage fails.
            # Apply the manager's current conservative projection to cached notices.
            projector=getattr(self.manager,'project_event_rows',None)
            if projector is not None:self.queue.pending=projector(self.queue.pending)
        finally:self.manager.lock.release()
        self.queue.pending = [event for event in self.queue.pending if is_speakable(event)]
        return True

    def should_preempt(self,event):
        if not self.collect():return True
        if not self.still_current(event):return True
        # A later terminal result supersedes an earlier result even if the old
        # audio was already being synthesized or had urgent priority.
        if self.queue.superseded_by_terminal(event):return True
        if event.get('announcement',{}).get('priority')=='urgent':return False
        return any(item.get('announcement',{}).get('priority')=='urgent' for item in self.queue.pending)

    def once(self):
        if self.stop_event.is_set() or not self.collect():return
        if not self.queue.pending or not self.voice_lock.acquire(blocking=False):
            return
        generation = None
        owner = 'task-speech'
        try:
            with LOCK.open('a') as lock:
                try:fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:return  # CLI microphone owns the same lock
                try:generation = self.audio.acquire('SYNTHESIZING', owner, timeout_s=25)
                except AuthorityError:return
                self._audio_cleanup_verified = True  # no child has been started
                event = self.queue.pop()
                if not event or not self.still_current(event):return
                text = event.get('announcement', {}).get('text', '')
                if not isinstance(text, str) or not 1 <= len(text) <= 120:return
                with tempfile.TemporaryDirectory(prefix='rosdemo-tts-') as temp:
                    wav = str(Path(temp)/'announcement.wav')
                    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', PYTHONNOUSERSITE='1')
                    env.pop('PYTHONPATH', None);env.pop('PYTHONHOME', None)
                    with self.state_lock:self.phase='synthesizing'
                    self._audio_cleanup_verified = False
                    self.run([str(ROOT/'.venv-voice/bin/python'), str(ROOT/'tools/voice/tts.py'), '--text', text, '--wav', wav], check=True, capture_output=True, timeout=25, env=env,preempt_check=lambda:self.should_preempt(event))
                    self._audio_cleanup_verified = True
                    # Urgent events can arrive as the synthesis child exits, so
                    # check the queue again before starting any playback child.
                    if self.stop_event.is_set() or self.should_preempt(event) or event['announcement']['expires_unix_s'] < time.time():return
                    with self.state_lock:self.phase='playing'
                    self.audio.advance(owner, generation, timeout_s=65,cooldown_s=self.config['echo_cooldown_s'])
                    try:
                        self._audio_cleanup_verified = False
                        self.run(['aplay', '-q', '-D', self.config['device'], wav], check=True, capture_output=True, timeout=65,preempt_check=lambda:self.should_preempt(event))
                        self._audio_cleanup_verified = True
                    except SpeechPreempted:
                        self._audio_cleanup_verified = True
                        raise
                    finally:
                        # A partially played or cancelled utterance can still echo.
                        # Keep both locks throughout cooldown, even during shutdown.
                        with self.state_lock:self.phase='cooldown'
                        # Preserve the file/thread lock through echo cooldown.
                        # The shared generation state carries cooldown too.
                        self.audio.complete(owner,generation,child_cleanup_verified=self._audio_cleanup_verified)
                        generation = None
                        time.sleep(self.config['echo_cooldown_s'])
                    with self.state_lock:self.last_played_sequence=event['sequence'];self.error=None;self.error_code=None
        except SpeechPreempted:
            # This exception's contract is an owned child already reaped.
            self._audio_cleanup_verified = True
            with self.state_lock:self.error=None;self.error_code='PREEMPTED_BY_NEW_EVENT'
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            # During playback's finally the phase is cooldown; this still means
            # the failing operation was playback, not synthesis.
            with self.state_lock:
                operation='PLAYBACK' if self.phase in ('playing','cooldown') else 'SYNTHESIS'
                self.error_code='OUTPUT_CANCELLED' if self.stop_event.is_set() else operation+('_TIMEOUT' if isinstance(exc,subprocess.TimeoutExpired) else '_FAILED')
                self.error=('语音播放' if operation=='PLAYBACK' else '语音合成')+'失败：'+type(exc).__name__
        finally:
            try:
                if generation is not None:
                    self.audio.complete(owner,generation,child_cleanup_verified=self._audio_cleanup_verified)
            finally:
                with self.state_lock:self.phase='idle'
                self.voice_lock.release()

    def loop(self):
        while not self.stop_event.is_set():
            try:self.once()
            except Exception as exc:
                with self.state_lock:self.error='播报服务异常：'+type(exc).__name__;self.error_code='WORKER_FAILED';self.phase='idle'
            self.stop_event.wait(.5)

    def request_stop(self):
        self.stop_event.set()

    def close(self,timeout=4):
        self.request_stop()
        # Playback cooldown can be configured up to three seconds.
        if self.thread:self.thread.join(timeout=timeout)
        stopped=not (self.thread and self.thread.is_alive())
        if not stopped:
            with self.state_lock:
                self.error='语音播报线程未能在时限内退出，仍在等待音频清理'
                self.error_code='SHUTDOWN_TIMEOUT'
        return stopped
