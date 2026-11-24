"""Generation-bound half-duplex audio coordination, no recording/playback IO."""
import threading
import time
from framework.authority_protocol import AuthorityError, identifier, number


class AudioInterlock:
    def __init__(self, *, clock=time.monotonic, cooldown_s=1.):
        self.clock = clock
        self.cooldown = number(cooldown_s, 'cooldown', maximum=3)
        self.lock = threading.Lock()
        self.state = 'IDLE'
        self.owner = None
        self.until = None
        self.generation = 0
        self.last_now = None
        self.played = False
        self.active_cooldown = self.cooldown

    def _now(self):
        try: now = number(self.clock(), 'audio clock')
        except (ValueError, TypeError):
            self.state = 'ERROR'
            raise AuthorityError('AUDIO_CLOCK_INVALID') from None
        if self.last_now is not None and now < self.last_now:
            self.state = 'ERROR'; raise AuthorityError('AUDIO_CLOCK_REGRESSED')
        self.last_now = now
        return now

    def acquire(self, kind, owner, *, timeout_s):
        if kind not in ('RECORDING', 'SYNTHESIZING', 'PLAYING'): raise ValueError('invalid audio operation')
        identifier(owner); number(timeout_s, 'audio timeout', minimum=.01, maximum=65)
        with self.lock:
            now = self._now()
            self._expire(now)
            if self.state != 'IDLE': raise AuthorityError('AUDIO_BUSY')
            self.generation += 1
            self.played = kind == 'PLAYING'
            self.active_cooldown = self.cooldown
            self.state, self.owner, self.until = kind, owner, now+timeout_s
            return self.generation

    def advance(self, owner, generation, *, timeout_s, cooldown_s=None):
        """Keep exclusive ownership while moving synthesis to playback."""
        number(timeout_s, 'audio timeout', minimum=.01, maximum=65)
        cooldown = self.cooldown if cooldown_s is None else number(cooldown_s, 'cooldown', maximum=3)
        with self.lock:
            now = self._now()
            self._expire(now)
            if (self.owner != owner or generation != self.generation
                    or self.state != 'SYNTHESIZING'):
                raise AuthorityError('AUDIO_OWNER_MISMATCH')
            self.state, self.until, self.played = 'PLAYING', now+timeout_s, True
            self.active_cooldown = cooldown

    def complete(self, owner, generation, *, child_cleanup_verified):
        """Runtime cleanup fact, including timed-out/preempted subprocesses.

        A timeout alone never frees the audio channel. Partial playback always
        incurs cooldown, even if playback failed or was cancelled.
        """
        with self.lock:
            now = self._now()
            self._expire(now)
            if (owner != self.owner or generation != self.generation
                    or self.state not in ('RECORDING', 'SYNTHESIZING', 'PLAYING', 'ERROR')):
                raise AuthorityError('AUDIO_OWNER_MISMATCH')
            if child_cleanup_verified is not True:
                self.state = 'ERROR'
                return False
            self.owner = None
            self.state = 'COOLDOWN' if self.played else 'IDLE'
            self.until = now+self.active_cooldown if self.played else None
            return True

    def finish(self, owner, generation):
        with self.lock:
            now = self._now()
            self._expire(now)
            if self.owner != owner or generation != self.generation or self.state not in ('RECORDING', 'SYNTHESIZING', 'PLAYING'):
                raise AuthorityError('AUDIO_OWNER_MISMATCH')
            was_playing = self.state == 'PLAYING'
            self.owner = None
            self.state = 'COOLDOWN' if was_playing else 'IDLE'
            self.until = now+self.active_cooldown if was_playing else None

    def _expire(self, now):
        if self.until is not None and now >= self.until:
            if self.state == 'COOLDOWN':
                self.state, self.until = 'IDLE', None
            else:
                # Timeout doesn't prove audio subprocess stopped; don't free lock.
                self.state = 'ERROR'

    def snapshot(self):
        with self.lock:
            self._expire(self._now())
            return dict(state=self.state, owner=self.owner, generation=self.generation,
                        audibility_verified=False, motion_authorized=False)

    def reconcile(self, owner, generation, *, child_cleanup_verified):
        with self.lock:
            if (self.state != 'ERROR' or owner != self.owner or generation != self.generation
                or child_cleanup_verified is not True):
                raise AuthorityError('AUDIO_CLEANUP_UNVERIFIED')
            now = self._now()
            self.state, self.owner = ('COOLDOWN' if self.played else 'IDLE'), None
            self.until = now+self.active_cooldown if self.played else None


class GenerationAnnouncements:
    """Generation-scoped bounded presentation queue; no task state authority."""
    def __init__(self, service_generation, *, capacity=10):
        from framework.announcements import Queue
        identifier(service_generation)
        if type(capacity) is not int or not 1 <= capacity <= 10:
            raise ValueError('invalid announcement capacity')
        self.generation = service_generation
        self.capacity = capacity
        self.queue = Queue()
        self.task_id = None

    def select_task(self, task_id):
        identifier(task_id)
        if self.task_id != task_id:
            self.queue.pending.clear()
            self.task_id = task_id

    def receive(self, generation, events, *, now=None):
        if generation != self.generation:
            return []
        accepted = [event for event in events if isinstance(event, dict) and event.get('task_id') == self.task_id]
        pending = self.queue.receive(accepted, now=now)
        while len(pending) > self.capacity:
            def priority(event):
                notice = event['announcement']
                return (2 if notice.get('priority') == 'urgent' else
                        1 if notice.get('task_state') in ('finished', 'interrupted') else 0)
            pending.pop(min(range(len(pending)), key=lambda i: priority(pending[i])))
        self.queue.pending = pending
        return list(self.queue.pending)
