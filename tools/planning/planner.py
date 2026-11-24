"""Bounded, isolated-in-process candidate planner; no execution integration."""
import math
import copy
import threading
import time

from .contracts import candidate, context, digest


class ProposalPlanner:
    def __init__(self, provider, *, clock=time.monotonic):
        self._provider = provider
        self._clock = clock
        self._lock = threading.Lock()
        self._worker = None

    def propose(self, text, context_supplier, *, timeout_s=3.0, ttl_s=30.0, cancel=None):
        """Run one provider at a time; timeout/cancel leaves a busy worker quarantined.

        Provider functions are trusted Python code, not a sandbox. They receive
        no execution hooks. A later process boundary is needed for untrusted code.
        """
        if not isinstance(text, str) or not 0 < len(text) <= 512:
            raise ValueError('invalid input')
        for name, value, lower, upper in (('timeout_s',timeout_s,.01,30),('ttl_s',ttl_s,.01,300)):
            if type(value) not in (int,float) or not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError('invalid '+name)
        cancel = cancel if cancel is not None else threading.Event()
        fail = lambda reason: {'kind':'failed','reason':reason,'motion_authorized':False}
        if cancel.is_set(): return fail('cancelled')
        try: initial = context(context_supplier())
        except Exception: return fail('invalid_context')
        with self._lock:
            if self._worker is not None and self._worker.is_alive(): return fail('provider_busy')
            done = threading.Event(); abandoned = threading.Event(); box = {}
            def run():
                try: box['result'] = self._provider(text, copy.deepcopy(initial), abandoned)
                except Exception: box['error'] = True
                finally: done.set()
            worker = threading.Thread(target=run, daemon=True, name='offline-proposal-provider')
            self._worker = worker
            deadline = self._clock()+timeout_s
            worker.start()
        while not done.is_set():
            if cancel.is_set(): abandoned.set(); return fail('cancelled')
            remaining = deadline-self._clock()
            if remaining <= 0: abandoned.set(); return fail('provider_timeout')
            done.wait(min(.02, remaining))
        if cancel.is_set(): abandoned.set(); return fail('cancelled')
        if self._clock() >= deadline: abandoned.set(); return fail('provider_timeout')
        if box.get('error'): return fail('provider_failed')
        try: latest = context(context_supplier())
        except Exception: return fail('invalid_context')
        try:
            if latest != initial: return fail('context_changed')
            plan = candidate(box.get('result'), initial)
        except (TypeError, ValueError, KeyError):
            return fail('invalid_provider_output')
        if cancel.is_set(): return fail('cancelled')
        if self._clock() >= deadline: return fail('provider_timeout')
        if plan['kind'] != 'plan': return dict(plan, motion_authorized=False)
        expiry = self._clock()+ttl_s
        return {'schema_version':1,'plan':plan,'context':initial,'plan_digest':digest(plan,initial,expiry),
                'expires_monotonic_s':expiry,'motion_authorized':False}
