"""Real identity transport with fake action messages; no ROS/device startup."""
import ast
from pathlib import Path
import sys
from types import SimpleNamespace as S

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'camera'))
from framework.errors import TaskError
from skills.navigation_goal import GoalBusy
from skills.navigation_transport import NavigationTransport
from nav_cancel_identity import _goal_bytes, cancellation_acknowledged
from search_cleanup import cancel_navigation, resolve_pending_navigation


class Future:
    def __init__(self, value=None, done=True):
        self.value, self.ready, self.callbacks = value, done, []
    def done(self): return self.ready
    def cancelled(self): return False
    def result(self):
        if isinstance(self.value, Exception): raise self.value
        return self.value
    def add_done_callback(self, callback):
        self.callbacks.append(callback)
        if self.ready: callback(self)
    def complete(self, value):
        self.value, self.ready = value, True
        for cb in self.callbacks: cb(self)


class Client:
    def __init__(self):
        self.sent = []
        self.submission = None
        self.handle = None
        self.result = Future(S(status=5), done=False)
        self.cancel = None
        self.calls = []
    def send_goal_async(self, goal, *, goal_uuid):
        self.sent.append((goal, goal_uuid))
        self.handle = S(accepted=True, status=2, goal_id=goal_uuid,
                        get_result_async=lambda: self.result,
                        cancel_goal_async=self.cancel_goal)
        return self.submission or Future(self.handle)
    def cancel_goal(self):
        self.calls.append('cancel')
        return self.cancel or Future(S(return_code=0, goals_canceling=[S(goal_id=self.handle.goal_id)]))
    def wait_for_server(self, **kwargs): return True


def setup():
    client = Client()
    count = iter(range(1, 100))
    transport = NavigationTransport(client, task_id='task-a',
        make_goal_id=lambda: S(uuid=[next(count)] * 16), goal_bytes=_goal_bytes)
    return client, transport


def test_exact_uuid_is_registered_before_send_and_repeated_read_is_idempotent():
    client, owner = setup()
    original = client.send_goal_async
    def send(goal, *, goal_uuid):
        row = owner.report()['current']
        assert row['state'] == 'submitting'
        assert row['identity'] == ('task-a', 'navigate-1', bytes(goal_uuid.uuid).hex())
        return original(goal, goal_uuid=goal_uuid)
    client.send_goal_async = send
    future = owner.send_goal_async('pose')
    handle = future.result()
    assert future.result() is handle
    assert bytes(handle.goal_id.uuid) == bytes(client.sent[0][1].uuid)
    assert owner.report()['current']['state'] == 'active'
    assert owner.report()['stopped_verified'] is None


def test_active_or_uncertain_goal_blocks_a_new_dispatch():
    client, owner = setup()
    owner.send_goal_async('first')
    with pytest.raises(TaskError, match='previous goal'): owner.send_goal_async('second')
    assert len(client.sent) == 1


@pytest.mark.parametrize('accepted', [None, 0, 1, 'false'])
def test_malformed_acceptance_remains_unresolved(accepted):
    client, owner = setup()
    client.submission = Future(S(accepted=accepted, goal_id=S(uuid=[1]*16)))
    future = owner.send_goal_async('pose')
    with pytest.raises(TaskError): future.result()
    assert owner.report()['current']['state'] == 'submitting'
    with pytest.raises(TaskError, match='previous goal'): owner.send_goal_async('other')
    assert len(client.sent) == 1


def test_other_goal_acceptance_cannot_bind_its_handle():
    client, owner = setup()
    client.submission = Future(S(accepted=True, goal_id=S(uuid=[99]*16)))
    with pytest.raises(TaskError, match='another goal'): owner.send_goal_async('pose').result()
    assert owner.report()['current']['state'] == 'submitting'


@pytest.mark.parametrize('response', [None, S(accepted=True), S(accepted=True, goal_id=S(uuid=[0]*16))])
def test_missing_acceptance_identity_cannot_be_adopted(response):
    client, owner = setup(); client.submission = Future(response)
    with pytest.raises(TaskError): owner.send_goal_async('pose').result()
    assert owner.report()['current']['navigation_terminal'] is False


def test_explicit_rejection_finishes_navigation_but_does_not_prove_stop():
    client, owner = setup()
    client.submission = Future(S(accepted=False, goal_id=S(uuid=[1]*16)))
    handle = owner.send_goal_async('pose').result()
    assert handle.accepted is False
    row = owner.report()['current']
    assert row['navigation_result'] == 'rejected' and row['stopped_verified'] is None
    client.submission = None
    owner.send_goal_async('next')
    assert len(client.sent) == 2


def test_missing_or_raised_send_future_is_not_a_rejection():
    for reply in (None, RuntimeError('lost response')):
        client, owner = setup()
        def send(goal, **kwargs):
            client.sent.append(goal)
            if isinstance(reply, Exception): raise reply
            return reply
        client.send_goal_async = send
        with pytest.raises((TaskError, RuntimeError)): owner.send_goal_async('pose')
        assert owner.report()['current']['submission_uncertain']
        with pytest.raises(TaskError, match='previous goal'): owner.send_goal_async('retry')
        assert len(client.sent) == 1


def test_pending_future_is_not_consumed_as_missing_acceptance():
    client, owner = setup(); client.submission = Future(done=False)
    future = owner.send_goal_async('pose')
    with pytest.raises(TaskError, match='pending'): future.result()
    client.submission.complete(client.handle)
    assert future.result().accepted


def test_callback_receives_identity_checked_future():
    client, owner = setup(); client.submission = Future(done=False)
    future = owner.send_goal_async('pose'); seen = []
    future.add_done_callback(lambda f: seen.append(f.result()))
    client.submission.complete(client.handle)
    assert seen == [future.result()]
    assert owner.report()['current']['state'] == 'active'


def test_cleanup_resolves_late_acceptance_and_waits_for_terminal():
    client, owner = setup(); client.submission = Future(done=False)
    future = owner.send_goal_async('pose'); events=[]
    def spin(f, **kwargs):
        events.append(kwargs['timeout_sec'])
        if f is future:
            client.submission.complete(client.handle)
        elif client.calls:
            client.result.complete(S(status=5))
    assert resolve_pending_navigation(future, False, spin) == 5
    row = owner.report()['current']
    assert row['cancel_requested'] and row['cancel_accepted'] is True
    assert row['navigation_result'] == 'cancelled' and row['stopped_verified'] is None
    assert client.calls == ['cancel']


def test_cancel_acknowledgement_is_not_a_terminal_or_stop():
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    reply = handle.cancel_goal_async().result()
    assert cancellation_acknowledged(reply, handle.goal_id)
    row = owner.report()['current']
    assert row['cancel_requested'] and row['cancel_accepted']
    assert row['state'] == 'active' and not row['navigation_terminal']
    with pytest.raises(TaskError, match='previous goal'): owner.send_goal_async('other')


def test_other_goal_cancel_receipt_cannot_confirm_cancellation():
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    client.cancel = Future(S(return_code=0, goals_canceling=[S(goal_id=S(uuid=[99]*16))]))
    reply = handle.cancel_goal_async().result()
    assert not cancellation_acknowledged(reply, handle.goal_id)
    assert owner.report()['current']['cancel_accepted'] is False
    assert not owner.report()['current']['navigation_terminal']


@pytest.mark.parametrize('status', [None, 2, 4.0, True, '4'])
def test_invalid_result_leaves_owned_goal_active(status):
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    client.result.complete(S(status=status))
    with pytest.raises(TaskError): handle.get_result_async().result()
    assert owner.report()['current']['state'] == 'active'


def test_success_after_cancel_remains_navigation_evidence_only():
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    handle.cancel_goal_async().result(); client.result.complete(S(status=4))
    assert handle.get_result_async().result().status == 4
    row = owner.report()['current']
    assert not row['navigation_succeeded_before_cancel']
    assert row['task_success_proven'] is False and row['stopped_verified'] is None


def test_late_old_results_cannot_mutate_new_goal():
    client, owner = setup(); old = owner.send_goal_async('first').result()
    late = old.get_result_async()
    client.result.complete(S(status=4)); old.get_result_async().result()
    owner.send_goal_async('second').result()
    before = owner.report()['current']
    with pytest.raises(TaskError): late.result()
    assert owner.report()['current'] == before


def test_handle_uuid_mutation_is_rejected_before_cancel_or_result_request():
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    client.handle.goal_id = S(uuid=[99]*16)
    for operation in (handle.cancel_goal_async, handle.get_result_async):
        with pytest.raises(TaskError): operation()
    assert client.calls == []


def test_owned_handle_terminal_status_supports_existing_cleanup_race():
    client, owner = setup(); handle = owner.send_goal_async('pose').result()
    client.handle.status = 6
    assert cancel_navigation(handle, lambda *args, **kwargs: None) == 6
    assert client.calls == []
    assert owner.report()['current']['navigation_result'] == 'aborted'
    assert owner.report()['current']['stopped_verified'] is None


def test_production_client_binding_uses_task_uuid_and_exports_distinct_evidence():
    source = (TOOLS / 'camera' / 'run_object_search.py').read_text()
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == 'NavigationTransport']
    assert len(calls) == 1
    assert ast.unparse(calls[0].args[0]) == 'raw_nav'
    assert ast.unparse(next(k.value for k in calls[0].keywords if k.arg == 'task_id')) == 'confirmer.task_id'
    assert "report['navigation_identity']=nav.report()" in source


def test_destroy_does_not_prove_goal_terminal_or_stop_and_rejects_new_send():
    client, owner = setup(); owner.send_goal_async('pose').result()
    client.destroy = lambda: client.calls.append('destroy')
    before = owner.report()['current']
    owner.destroy(); owner.destroy()
    assert client.calls == ['destroy'] and owner.report()['current'] == before
    with pytest.raises(TaskError, match='closed'): owner.send_goal_async('later')
    assert len(client.sent) == 1 and owner.report()['stopped_verified'] is None


def test_all_production_navigation_client_operations_are_supported():
    tree = ast.parse((TOOLS / 'camera' / 'run_object_search.py').read_text())
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
             and isinstance(n.value, ast.Name) and n.value.id == 'nav'}
    assert names
    assert all(callable(getattr(NavigationTransport, name, None)) for name in names)
