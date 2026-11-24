"""Task action adapter core. It never creates ROS motion publishers.

One HTTP submission per request ID; cancellation is scoped to that request or
its resulting task. A timeout or missing terminal evidence never proves stop.
"""
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class LocalBackend:
    def __init__(self, token_path=None, port=8083, timeout=2.0):
        self.token_path = Path(token_path or Path.home()/'rosdemo_tasks/access_token')
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError('invalid task manager port')
        self.url = f'http://127.0.0.1:{port}/api/v1/'
        self.timeout = timeout

    def request(self, path, body=None):
        token = self.token_path.read_text().strip()
        data = json.dumps(body, allow_nan=False).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data,
                headers={'Authorization': 'Bearer '+token, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError('invalid manager response')
        return result

    def submit(self, payload): return self.request('tasks', payload)
    def capabilities(self): return self.request('bridge-capabilities')
    def request_status(self, request_id, owner_nonce=None):
        if owner_nonce is not None:
            # Keep the private capability out of URL/access logs.
            return self.request('bridge/receipt', {'request_id':request_id, 'owner_nonce':owner_nonce})
        return self.request('requests/status?' + urllib.parse.urlencode({'id':request_id}))
    def status(self): return self.request('status')
    def cancel_preparing(self, request_id, owner_nonce):
        return self.request('preparation/cancel', {'request_id': request_id, 'owner_nonce': owner_nonce})
    def cancel_task(self, task_id, owner_nonce):
        return self.request('cancel', {'task_id': task_id, 'owner_nonce': owner_nonce})


def run_task(backend, request, cancel_event, feedback=lambda _: None,
             max_seconds=1200., cancel_grace_s=60., poll_interval=.25, clock=time.monotonic):
    request_id = request['request_id']
    try:
        capabilities = backend.capabilities()
        if (capabilities.get('schema_version') != 1 or capabilities.get('scoped_preparation_cancel') is not True
                or capabilities.get('start_deadline_monotonic') is not True or capabilities.get('local_task_owner') is not True
                or capabilities.get('ownership_bound_submission_v1') is not True):
            raise ValueError('incompatible manager')
    except Exception:
        return {'bridge_state':'failed', 'reason':'manager_capabilities_unavailable',
                'request_id':request_id, 'task_id':None, 'stopped_verified':None}
    if cancel_event.is_set():
        return {'bridge_state':'interrupted', 'reason':'cancelled_before_submission',
                'request_id':request_id, 'task_id':None, 'stopped_verified':None}
    # Do not take over a task previously admitted by another Action goal or
    # entry point. request_status has no ownership nonce and is not an atomic
    # admission check; the duplicate response check below is still necessary.
    try:
        existing = backend.request_status(request_id)
        if existing.get('accepted') is not False:
            return {'bridge_state':'interrupted', 'reason':'request_already_exists_or_unknown',
                    'request_id':request_id, 'task_id':existing.get('task_id'), 'stopped_verified':None}
    except Exception:
        return {'bridge_state':'interrupted', 'reason':'request_identity_unavailable',
                'request_id':request_id, 'task_id':None, 'stopped_verified':None}
    if cancel_event.is_set():
        return {'bridge_state':'interrupted', 'reason':'cancelled_before_submission',
                'request_id':request_id, 'task_id':None, 'stopped_verified':None}
    start_deadline = clock()+min(60.,max_seconds,cancel_grace_s)
    # Private random admission identity: request_id alone is a caller-supplied
    # idempotency key and can race another client using the same value. The
    # manager must bind this nonce atomically to preparation AND the resulting
    # task, enforce it on cancellation, and never disclose it in its status.
    owner_nonce = secrets.token_urlsafe(32)
    request = dict(request, start_deadline_monotonic_s=start_deadline, owner_nonce=owner_nonce)
    submission = {'done': False, 'response': None, 'error': None}
    def submit_once():
        try: submission['response'] = backend.submit(dict(request))
        except Exception as exc: submission['error'] = type(exc).__name__
        finally: submission['done'] = True
    worker = threading.Thread(target=submit_once, daemon=True)
    worker.start()
    deadline = clock() + max_seconds
    cancelling_at = None
    task_id = None
    admitted_by_this_call = False
    while True:
        now = clock()
        if now >= deadline and cancelling_at is None:
            cancel_event.set()
        cancelling = cancel_event.is_set()
        if cancelling and cancelling_at is None: cancelling_at = now
        if cancelling_at is not None and now - cancelling_at >= cancel_grace_s:
            return {'bridge_state': 'interrupted', 'reason': 'cancel_or_timeout_unconfirmed',
                    'request_id': request_id, 'task_id': task_id, 'stopped_verified': None}
        try:
            response = submission['response']
            if isinstance(response, dict) and isinstance(response.get('id'), str):
                if response.get('duplicate') is not False:
                    return {'bridge_state':'interrupted', 'reason':'submission_identity_unconfirmed',
                            'request_id':request_id, 'task_id':response['id'], 'stopped_verified':None}
                if task_id is not None and task_id != response['id']:
                    return {'bridge_state':'interrupted', 'reason':'submission_identity_conflict',
                            'request_id':request_id, 'task_id':None, 'stopped_verified':None}
                task_id = response['id']; admitted_by_this_call = True
            uncertain_submit = submission['done'] and submission['error'] is not None
            if uncertain_submit and cancelling_at is None:
                # Once submission is ambiguous, do not leave a task running
                # detached from this Action goal. Request bounded cancellation.
                cancel_event.set()
                cancelling_at = now
                cancelling = True
            if task_id is None and (cancelling or uncertain_submit):
                # Repeated while submission is pending: covers cancel arriving
                # just before the manager starts preparing this request. An
                # HTTP timeout does not mean the server stopped preparing.
                try: backend.cancel_preparing(request_id, owner_nonce)
                except Exception: pass  # admission may already have completed; inspect receipt
            if task_id is None:
                receipt = backend.request_status(request_id, owner_nonce)
                if receipt.get('accepted') is True and isinstance(receipt.get('task_id'), str):
                    if receipt.get('owned_by_caller') is True:
                        task_id = receipt['task_id']; admitted_by_this_call = True
                    elif submission['done']:
                        return {'bridge_state':'interrupted', 'reason':'submission_identity_unconfirmed',
                                'request_id':request_id, 'task_id':receipt['task_id'], 'stopped_verified':None}
                elif uncertain_submit and receipt.get('accepted') is False and now >= start_deadline:
                    # Until the deadline expires, the manager may still launch
                    # after returning an earlier negative receipt.
                    return {'bridge_state':'interrupted', 'reason':'submission_unconfirmed_after_deadline',
                            'request_id':request_id, 'task_id':None, 'stopped_verified':None}
            if task_id is not None:
                if cancelling and admitted_by_this_call:
                    try: backend.cancel_task(task_id, owner_nonce)
                    except Exception: pass  # inspect task state; never infer success
                snapshot = backend.status();state = snapshot.get('current')
                if isinstance(state, dict) and state.get('id') == task_id:
                    feedback({'request_id':request_id, 'task_id':task_id,
                              'state':state.get('state'), 'message':state.get('message')})
                    if state.get('state') in ('finished','interrupted'):
                        result = state.get('result') or {}
                        stop = result.get('stopped_verified') if isinstance(result,dict) else None
                        outcome = (state.get('outcome') or {}).get('code')
                        ownership = snapshot.get('motion_ownership')
                        released = isinstance(ownership,dict) and ownership.get('state')=='free' and ownership.get('record') is None
                        cleanup_errors = result.get('cleanup_errors',[]) if isinstance(result,dict) else None
                        handoff_clear = released and isinstance(cleanup_errors,list) and not cleanup_errors
                        if cancelling:
                            confirmed_cancel = state.get('cancel_requested') is True or result.get('cancelled') is True
                            terminal = 'cancelled' if confirmed_cancel and stop is True and handoff_clear else 'interrupted'
                        else:
                            terminal = 'succeeded' if outcome == 'success' and stop is True and handoff_clear else 'failed'
                        return {'bridge_state':terminal, 'request_id':request_id, 'task_id':task_id,
                                'stopped_verified':stop,'handoff_clear':handoff_clear,'task':state}
        except Exception:
            # Temporary HTTP errors do not prove rejection, cancellation or stop.
            pass
        time.sleep(poll_interval)
