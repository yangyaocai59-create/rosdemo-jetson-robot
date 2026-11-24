import ast
import hashlib
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from return_map_identity import MapIdentityError, verify_disk_digest, verify_slam_parameters
from framework.errors import TaskError
from framework.map_bundle import snapshot,snapshot_with_spin,MapBundleError


def param(value, kind=4):
    return SimpleNamespace(type=kind, string_value=value)


def test_slam_parameter_path_and_mode_are_checked(tmp_path):
    prefix = tmp_path / 'map'
    verify_slam_parameters([param(str(prefix)), param('localization')], prefix)
    for values in ([param(str(prefix)), param('mapping')],
                   [param(str(prefix)), param('localization', 0)],
                   [param(str(tmp_path / 'another')), param('localization')],
                   [param(str(prefix))], None):
        with pytest.raises(MapIdentityError):
            verify_slam_parameters(values, prefix)


def test_disk_fingerprint_matches_and_fails_closed_on_change(tmp_path):
    path = tmp_path / 'map.pgm'
    path.write_bytes(b'map content')
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    assert verify_disk_digest(path, expected, lambda _: time.sleep(.001)) == expected
    path.write_bytes(b'different map')
    with pytest.raises(MapIdentityError, match='differs'):
        verify_disk_digest(path, expected, lambda _: time.sleep(.001))
    path.unlink()
    with pytest.raises(MapIdentityError, match='unavailable'):
        verify_disk_digest(path, expected, lambda _: time.sleep(.001))


def test_stuck_disk_worker_times_out_while_spin_continues():
    release = threading.Event()
    calls = []
    def stuck(_):
        release.wait(1)
        return 'a' * 64
    def spin(_):
        calls.append(1)
        time.sleep(.001)
    try:
        with pytest.raises(MapIdentityError, match='timed out'):
            verify_disk_digest('/unused', 'a'*64, spin, timeout_s=.03, digest_fn=stuck)
        assert len(calls) > 1
    finally:
        release.set()


def test_guard_exception_is_not_hidden_or_converted():
    release = threading.Event()
    class SafetyStopped(Exception):
        pass
    def stuck(_):
        release.wait(1)
        return 'a' * 64
    def spin(_):
        raise SafetyStopped()
    try:
        with pytest.raises(SafetyStopped):
            verify_disk_digest('/unused', 'a'*64, spin, digest_fn=stuck)
    finally:
        release.set()


def test_production_binds_identity_check_to_mission_return_path():
    source = (Path(__file__).resolve().parents[1] / 'run_object_search.py').read_text()
    tree = ast.parse(source)
    main = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == 'main')
    # The actual ordering is now exercised through the production mission in
    # test_search_visual_flow (including failed map check => no return goal).
    # Here ensure that production supplies its real checker, not a no-op.
    missions = [x for x in ast.walk(main) if isinstance(x, ast.Call)
                and ast.unparse(x.func) == 'SearchMission']
    assert len(missions) == 1
    binding = next(k.value for k in missions[0].keywords if k.arg == 'verify_return_map')
    assert isinstance(binding, ast.Name) and binding.id == 'verify_return_map_identity'
    verify = next(x for x in main.body if isinstance(x, ast.FunctionDef) and x.name == 'verify_return_map_identity')
    names = {ast.unparse(x.func) for x in ast.walk(verify) if isinstance(x, ast.Call)}
    assert {'spin', 'guard', 'verify_slam_parameters', 'snapshot_with_spin'} <= names
    assert not any('send_goal' in name or 'return_to_departure' in name for name in names)


def test_production_return_check_uses_guarded_spin_and_rejects_changed_map(tmp_path):
    # Exercise the actual nested function with fake ROS responses, no ROS graph.
    source = (Path(__file__).resolve().parents[1] / 'run_object_search.py').read_text()
    tree = ast.parse(source)
    main = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == 'main')
    fn = next(x for x in main.body if isinstance(x, ast.FunctionDef) and x.name == 'verify_return_map_identity')
    tree = ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[]))
    prefix = tmp_path / 'map'
    path = Path(str(prefix) + '.pgm')
    path.write_bytes(b'original')
    Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n')
    for ext in ('.posegraph','.data'):Path(str(prefix)+ext).write_bytes(b'fake graph')
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    calls = []
    class Future:
        def __init__(self): self.times = 0
        def done(self):
            self.times += 1
            return self.times > 2
        def result(self):
            return SimpleNamespace(values=[param(str(prefix)), param('localization')])
    class Client:
        def service_is_ready(self): return True
        def call_async(self, _): return Future()
    class Node:
        def record(self, event, data): calls.append((event, data))
    ns = dict(time=time, handle=None, pending_goal_future=None, submission_uncertain=False,
              TaskError=TaskError, guard=lambda: calls.append('guard'),
              check_localization_session=lambda **kw:calls.append(('session',kw)),
              stage=lambda *x: calls.append(('stage', x)),
              spin=lambda _: (calls.append('spin'), time.sleep(.001)),
              map_parameters=Client(), GetParameters=SimpleNamespace(Request=lambda **kw: kw),
              environment={'map_prefix':str(prefix)}, initial_map_hash=expected,initial_map_bundle=snapshot(prefix),snapshot_with_spin=snapshot_with_spin,MapBundleError=MapBundleError,
              verify_slam_parameters=verify_slam_parameters, verify_disk_digest=verify_disk_digest,
              MapIdentityError=MapIdentityError, n=Node())
    exec(compile(tree, '<production-return-check>', 'exec'), ns)
    ns['verify_return_map_identity']()
    assert calls.count('guard') == 2 and calls.count('spin') >= 2
    event = next(row for row in calls if isinstance(row, tuple) and row[0] == 'return_map_identity_checked')
    assert event[1]['proves_in_memory_map'] is False
    # A map/mode change while the disk fingerprint is being read must be
    # detected by a new ROS response, not the already-completed first future.
    class ChangedModeFuture(Future):
        def result(self):
            return SimpleNamespace(values=[param(str(prefix)), param('mapping')])
    class ChangedClient(Client):
        def __init__(self): self.query_count = 0
        def call_async(self, _):
            self.query_count += 1
            return Future() if self.query_count == 1 else ChangedModeFuture()
    changed = ChangedClient()
    ns['map_parameters'] = changed
    records_before = sum(isinstance(row, tuple) and row[0] == 'return_map_identity_checked' for row in calls)
    with pytest.raises(TaskError) as exc:
        ns['verify_return_map_identity']()
    assert exc.value.detail['reason'] == 'RETURN_MAP_IDENTITY_UNCONFIRMED'
    assert changed.query_count == 2
    assert sum(isinstance(row, tuple) and row[0] == 'return_map_identity_checked' for row in calls) == records_before
    # Waiting for the second query must continue pumping the existing safety
    # guard and must propagate its exception instead of recording success.
    class SafetyStopped(Exception): pass
    class Immediate(Future):
        def done(self): return True
    class Never(Future):
        def done(self): return False
    class SlowSecond(Client):
        def __init__(self): self.query_count = 0
        def call_async(self, _):
            self.query_count += 1
            return Immediate() if self.query_count == 1 else Never()
    slow = SlowSecond()
    ns['map_parameters'] = slow
    real_digest, real_spin = ns['snapshot_with_spin'], ns['spin']
    ns['snapshot_with_spin'] = lambda *args,**kw: snapshot(prefix)
    def guard_stops(_): raise SafetyStopped()
    ns['spin'] = guard_stops
    with pytest.raises(SafetyStopped):
        ns['verify_return_map_identity']()
    assert slow.query_count == 2
    assert sum(isinstance(row, tuple) and row[0] == 'return_map_identity_checked' for row in calls) == records_before
    ns['snapshot_with_spin'], ns['spin'] = real_digest, real_spin
    ns['map_parameters'] = Client()
    path.write_bytes(b'changed')
    with pytest.raises(TaskError) as exc:
        ns['verify_return_map_identity']()
    assert exc.value.detail['reason'] == 'RETURN_MAP_IDENTITY_UNCONFIRMED'
    ns['handle'] = object()
    with pytest.raises(TaskError) as exc:
        ns['verify_return_map_identity']()
    assert exc.value.detail['reason'] == 'RETURN_GOAL_PENDING'
