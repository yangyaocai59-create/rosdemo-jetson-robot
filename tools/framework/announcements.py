"""Bounded, non-authoritative task announcements; never controls the robot."""
import copy
import math
import time


def _number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def _task(event):
    return event.get('task_id') or event['announcement'].get('task_id')


class Queue:
    def __init__(self):
        self.last_sequence = 0
        self.started = time.time()
        self.pending = []
        # Do not let a delayed progress record revive an already finished task.
        # This is only a presentation cache, bounded independently of history.
        self._terminal = {}

    def receive(self, events, now=None):
        now = time.time() if now is None else now
        # Persisted legacy/corrupt records may lack announcement or contain bad
        # timestamps. Skip them instead of poisoning the queue permanently.
        valid_sequence = [e for e in events if isinstance(e, dict)
                          and type(e.get('sequence')) is int and e['sequence'] > 0]
        for event in sorted(valid_sequence, key=lambda item: item['sequence']):
            seq = event['sequence']
            if seq <= self.last_sequence:
                continue
            self.last_sequence = seq
            a = event.get('announcement')
            if not isinstance(a, dict) or not _number(event.get('unix_s')) or not _number(a.get('expires_unix_s')):
                continue
            task = event.get('task_id') or a.get('task_id')
            if task is not None and (not isinstance(task, str) or not task):
                continue
            terminal = a.get('task_state') in ('finished', 'interrupted')
            if task and terminal:
                self._terminal[task] = seq
                if len(self._terminal) > 200:
                    self._terminal.pop(next(iter(self._terminal)))
                # Expired terminal notices still invalidate older progress.
                self.pending = [p for p in self.pending if _task(p) != task]
            elif task and task in self._terminal:
                continue
            if event['unix_s'] < self.started or a['expires_unix_s'] < now:
                continue
            if task and not terminal:
                self.pending = [p for p in self.pending if not (p.get('code') == 'progress' and _task(p) == task)]
            elif not task and event.get('code') == 'progress':
                self.pending = [p for p in self.pending if p.get('code') != 'progress']
            self.pending.append(copy.deepcopy(event))
            while len(self.pending) > 10:
                def importance(item):
                    notice = item['announcement']
                    return 2 if notice.get('priority') == 'urgent' else 1 if notice.get('task_state') in ('finished', 'interrupted') else 0
                self.pending.pop(min(range(len(self.pending)), key=lambda i: importance(self.pending[i])))
        self.pending = [e for e in self.pending if e['announcement']['expires_unix_s'] >= now]
        return copy.deepcopy(self.pending)

    def pop(self, recording=False, now=None):
        self.receive([], now)
        if recording or not self.pending:
            return None
        urgent = next((i for i, e in enumerate(self.pending) if e['announcement'].get('priority') == 'urgent'), 0)
        return self.pending.pop(urgent)

    def superseded_by_terminal(self, event):
        """A newer final record invalidates even an announcement in synthesis."""
        task = _task(event)
        return bool(task and self._terminal.get(task, 0) > event['sequence'])
