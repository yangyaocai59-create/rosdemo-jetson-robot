"""Search uses best-effort dynamic TF while leaving static TF defaults intact."""
import ast
from pathlib import Path


def test_search_listener_limits_only_dynamic_qos():
    path = Path(__file__).resolve().parents[1] / 'run_object_search.py'
    tree = ast.parse(path.read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and
             isinstance(n.func, ast.Name) and n.func.id == 'TransformListener']
    assert len(calls) == 1
    keys = {k.arg: k.value for k in calls[0].keywords}
    assert set(keys) == {'qos'}
    assert isinstance(keys['qos'], ast.Name) and keys['qos'].id == 'qos_profile_sensor_data'
