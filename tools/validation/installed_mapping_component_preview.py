#!/usr/bin/env python3
"""Actual installed SLAM, synthetic scan/TF, no hardware or movement.

Explicit opt-in only, localhost domain 147. The controller/output/wheel facts
are injected fixtures; this does NOT verify a physical zero-speed chain.
The installed mapper can be from a previous frozen release. Report both that
identity and the current source adapter, never claim an activated new release.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'src/rosdemo_localization_context'))


def run(output, manifest_path):
    if os.environ.get('ROS_LOCALHOST_ONLY') != '1' or os.environ.get('ROS_DOMAIN_ID') != '147':
        raise RuntimeError('fixed isolated localhost domain 147 required')
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=False)
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from sensor_msgs.msg import LaserScan
    from geometry_msgs.msg import TransformStamped
    from tf2_msgs.msg import TFMessage
    from tf2_ros import StaticTransformBroadcaster
    from rclpy.time import Time
    from framework.localization_epoch import LocalizationContextAuthority
    from runtime.manager import Runtime
    from runtime.mapping_component import ENV_KEYS, ROOM_OVERRIDES
    from rcl_interfaces.srv import GetParameters
    from rclpy.parameter import parameter_value_to_python
    from runtime.mapping_observations import RosMappingBootstrapObserver
    from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator
    manifest = json.loads(Path(manifest_path).read_text())
    report = dict(schema_version=1, scope='actual_installed_slam_with_synthetic_sensors', passed=False,
        hardware_verified=False, motion_submitted=False, production_chain_replaced=False,
        zero_facts_source='injected_fake_output_authority_producer_and_wheel_facts',
        mapper_manifest=str(Path(manifest_path).resolve()),
        observed_source_release_id=manifest['observed_source_release_id'],
        installed_tree_digest=manifest['installed_tree_digest'], checks=[])
    names = ['tools/runtime/mapping_component.py', 'tools/runtime/mapping_preparation.py',
             'tools/runtime/manager.py', 'tools/runtime/mapping_observations.py',
             'src/rosdemo_localization_context/rosdemo_localization_context/coordinator.py']
    report['workspace_adapter_sha256'] = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}
    rclpy.init(); executor = MultiThreadedExecutor(num_threads=2)
    node = rclpy.create_node('mapping_component_synthetic_input')
    executor.add_node(node)
    thread = None; owner = None; observer = None; gate = None; errors = []
    def spin():
        try: executor.spin()
        except BaseException as exc: errors.append(repr(exc))
    def zero(change):
        return dict(schema_version=1, change_id=change, boot_id='fixture-boot',
            authority_generation='fixture-authority', generated_monotonic_s=time.monotonic(),
            final_output_zero=True, nonzero_authorized=False, stopped_verified=True, producer_quiescent=True)
    try:
        scans = node.create_publisher(LaserScan, '/scan', 10)
        transforms = node.create_publisher(TFMessage, '/tf', 10)
        static = StaticTransformBroadcaster(node)
        fixed = TransformStamped(); fixed.header.stamp = node.get_clock().now().to_msg()
        fixed.header.frame_id = 'base_footprint'; fixed.child_frame_id = 'laser'
        fixed.transform.rotation.w = 1.; static.sendTransform(fixed)
        def publish():
            stamp = node.get_clock().now().to_msg()
            transform = TransformStamped(); transform.header.stamp = stamp
            transform.header.frame_id = 'odom'; transform.child_frame_id = 'base_footprint'
            transform.transform.rotation.w = 1.
            transforms.publish(TFMessage(transforms=[transform]))
            scan = LaserScan(); scan.header.stamp = stamp; scan.header.frame_id = 'laser'
            scan.angle_min = -math.pi; scan.angle_max = math.pi; scan.angle_increment = math.pi / 180.
            scan.range_min = .05; scan.range_max = 16.; scan.scan_time = .1
            scan.ranges = [2. / max(abs(math.cos(-math.pi + i * math.pi / 180.)),
                                   abs(math.sin(-math.pi + i * math.pi / 180.))) for i in range(361)]
            scans.publish(scan)
        timer = node.create_timer(.1, publish)
        context = LocalizationContextAuthority('fixture-boot', revoke=lambda _: None)
        def ready(session, pid):
            nonlocal observer
            if observer is None:
                observer = RosMappingBootstrapObserver(node, session_id=session, boot_id='fixture-boot',
                                                       zero_supplier=zero)
            if errors: raise RuntimeError('synthetic executor failed')
            if observer.error: raise RuntimeError(observer.error)
            # Humble's tf2 binding can return the integer 0/1. Adapt the ROS
            # API here; keep the preparation owner's strict boolean contract.
            return (observer.record is not None
                    and bool(observer.buffer.can_transform('map', 'base_footprint', Time())))
        runtime = Runtime(output / 'runtime', 'unused.sh', lambda _: None, scan=lambda: [])
        env = {key: os.environ[key] for key in ENV_KEYS if key in os.environ}
        env['ROS_LOG_DIR'] = str(output / 'ros_logs')
        adapter = runtime.attach_installed_mapping(manifest, environment=env, log_path=output / 'mapper.log',
            boot_id='fixture-boot', ready_probe=ready, zero_supplier=lambda ticket: zero(ticket['change_id']),
            invalidate_context=context.invalidate_mapping)
        owner = runtime.mapping_preparation
        gate = LocalizationChangeCoordinator(context, mode='mapping', stop_evidence=lambda t: zero(t['change_id']),
            apply_native=lambda *a: (_ for _ in ()).throw(AssertionError('no map load')),
            prepare_mapping=runtime.prepare_mapping, observe_mapping=lambda s: observer.observe(s),
            mapping_confirmation=runtime.mapping_confirmation, mapping_admission=runtime.mapping_admission,
            reserve_mapping=runtime.reserve_mapping, finish_mapping=runtime.finish_mapping)
        thread = threading.Thread(target=spin, daemon=True); thread.start()
        # Let discovery settle; refuse to coexist with unrelated isolated nodes.
        time.sleep(.6)
        assert node.get_node_names() == [node.get_name()]
        assert not node.get_publishers_info_by_topic('/map')
        assert not node.get_publishers_info_by_topic('/cmd_vel')
        row = gate.initialize_mapping(request_id='installed-mapper')
        confirmed = gate.confirm_mapping('installed-mapper', row['ticket']['change_id'], alignment_confirmed=True)
        assert confirmed['state'] == 'READY'
        assert confirmed['context']['map_identity_kind'] == 'live_mapping_session'
        assert confirmed['context']['map_bundle_digest'] is None
        # Only synthetically generated odom and real SLAM TF exist in this test.
        assert len(node.get_publishers_info_by_topic('/map')) == 1
        assert not node.get_publishers_info_by_topic('/cmd_vel')
        services = dict(node.get_service_names_and_types())
        assert '/slam_toolbox/deserialize_map' not in services
        assert adapter.private_prefix + '/load_map' in services
        assert '/initialpose' not in dict(node.get_topic_names_and_types())
        client = node.create_client(GetParameters, '/slam_toolbox/get_parameters')
        assert client.wait_for_service(timeout_sec=3.)
        future = client.call_async(GetParameters.Request(names=[key for key, _ in ROOM_OVERRIDES]))
        completed = threading.Event()
        future.add_done_callback(lambda _: completed.set())
        assert completed.wait(3.) and future.result() is not None
        observed = {key: parameter_value_to_python(value)
                    for (key, _), value in zip(ROOM_OVERRIDES, future.result().values)}
        assert observed == dict(ROOM_OVERRIDES)
        assert all(type(observed[key]) is type(expected) for key, expected in ROOM_OVERRIDES)
        report['observed_mapper_parameters'] = observed
        node.destroy_client(client)
        report.update(component=adapter.snapshot(), context=confirmed['context'], cmd_vel_publishers=0,
            checks=['actual_installed_mapper_owned', 'synthetic_scan_produces_map_and_tf',
                    'fresh_map_context_ready', 'native_mutation_endpoints_private', 'no_velocity_publisher',
                    'live_mapper_parameters_match_fixed_room_profile'])
        retired = gate.retire_mapping('installed-mapper', row['ticket']['change_id'])
        assert retired['state'] == 'RETIRED' and context.current()['state'] == 'INVALID'
        report['retirement'] = retired
        report['checks'].append('actual_mapper_reaped_and_context_retired')
        report['passed'] = True
    except BaseException as exc:
        report['error'] = repr(exc)
        if observer:
            report['observation_failure'] = dict(code=observer.error, detail=observer.error_detail,
                                                record=observer.record)
        raise
    finally:
        if gate: gate.close()
        if owner:
            try: report['cleanup'] = owner.close()
            except BaseException as exc:
                report['cleanup_error'] = repr(exc); report['passed'] = False
        executor.shutdown(timeout_sec=3.)
        if thread: thread.join(3.)
        joined = thread is None or not thread.is_alive()
        report['executor_cleaned'] = joined and not errors
        report['executor_errors'] = errors
        if not report['executor_cleaned']: report['passed'] = False
        if joined:
            if observer: observer.close()
            executor.remove_node(node); node.destroy_node()
        rclpy.shutdown()
        (output / 'report.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    return report['passed']


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True); parser.add_argument('--installed-manifest', required=True)
    args = parser.parse_args()
    raise SystemExit(0 if run(args.output, args.installed_manifest) else 1)
