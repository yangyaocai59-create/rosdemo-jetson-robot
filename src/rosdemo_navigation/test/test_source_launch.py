"""Inspect actual launch descriptions without executing any action or ROS node."""
import importlib.util
from pathlib import Path
import sys

import pytest
from launch import LaunchContext
from launch_ros.actions import Node, ComposableNodeContainer

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'src/rosdemo_motion_guard'))


def describe(monkeypatch, backend, motion):
    spec = importlib.util.spec_from_file_location('navigation_source_launch',
        ROOT/'src/rosdemo_navigation/launch/navigation.launch.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'get_package_share_directory', lambda name: str(ROOT/'src'/name))
    monkeypatch.setattr(Node, 'execute', lambda *a: pytest.fail('launch must never execute'))
    nodes = []
    def node(**kwargs):
        nodes.append(kwargs)
        return Node(**kwargs)
    monkeypatch.setattr(module, 'Node', node)
    context = LaunchContext()
    context.launch_configurations.update(enable_motion=motion, control_backend=backend,
        params_file=str(ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml'),
        dds_profile=str(ROOT/'src/rosdemo_navigation/config/fastdds_udp.xml'),
        authority_socket='/private/authority.sock', authority_generation='authority', authority_boot_id='boot')
    actions = module.start_navigation(context)
    return nodes, actions


def test_source_only_keeps_all_nav_guards_but_has_no_device_or_final_output(monkeypatch):
    nodes, actions = describe(monkeypatch, 'lease_source_v1', 'false')
    assert [n['executable'] for n in nodes] == ['scan_cmd_vel_guard.py', 'nav2_startup_guard.py']
    params = nodes[0]['parameters'][0]
    assert params == dict(input_topic='/navigation/cmd_vel_collision',
        output_topic='/navigation/cmd_vel_scan_guarded', scan_topic='/scan', scan_timeout_s=.35)
    assert sum(isinstance(a, ComposableNodeContainer) for a in actions) == 1
    assert all(n['package'] == 'rosdemo_navigation' for n in nodes)


@pytest.mark.parametrize('backend,motion,output,final', [
    ('legacy','false','/navigation/cmd_vel_preview', None),
    ('legacy','true','/cmd_vel', None),
    ('lease_v1','false','/navigation/cmd_vel_scan_guarded', 'lease_guard_preview'),
    ('lease_v1','true','/navigation/cmd_vel_scan_guarded', 'lease_guard_controlled'),
])
def test_existing_routes_are_unchanged(monkeypatch, backend, motion, output, final):
    nodes, _ = describe(monkeypatch, backend, motion)
    assert nodes[0]['parameters'][0]['output_topic'] == output
    found = [n['executable'] for n in nodes if n['package'] == 'rosdemo_motion_guard']
    assert found == ([final] if final else [])


def test_source_only_rejects_real_output_before_constructing_nodes(monkeypatch):
    with pytest.raises(ValueError, match='cannot own real motion'):
        describe(monkeypatch, 'lease_source_v1', 'true')
