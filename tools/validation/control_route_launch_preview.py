#!/usr/bin/env python3
"""Construct installed launch actions; never execute a launch or ROS node."""
import argparse
import importlib.util
import json
from pathlib import Path


def load(path):
    spec=importlib.util.spec_from_file_location('foundation_launch_under_test',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def run(output):
    from ament_index_python.packages import get_package_share_directory
    from launch import LaunchContext
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    navigation=Path(get_package_share_directory('rosdemo_navigation'))
    module=load(navigation/'launch/navigation.launch.py')
    native_node=module.Node;records=[]
    def observe_node(**kwargs):
        action=native_node(**kwargs)
        records.append(kwargs)
        return action
    module.Node=observe_node
    profiles=[]
    for backend,motion in (('legacy',False),('lease_v1',False),('lease_v1',True)):
        context=LaunchContext()
        context.launch_configurations.update(enable_motion=str(motion).lower(),control_backend=backend,
            dds_profile=str(navigation/'config/fastdds_udp.xml'),params_file=str(navigation/'config/nav2.yaml'),
            authority_socket='/private/authority.sock',authority_generation='fake-generation',authority_boot_id='fake-boot')
        records.clear();actions=module.start_navigation(context)
        scans=[r for r in records if r.get('executable')=='scan_cmd_vel_guard.py']
        finals=[r for r in records if r.get('package')=='rosdemo_motion_guard']
        assert len(scans)==1 and actions
        scan_output=scans[0]['parameters'][0]['output_topic']
        if backend=='legacy':assert scan_output=='/navigation/cmd_vel_preview' and not finals
        else:
            assert scan_output=='/navigation/cmd_vel_scan_guarded' and len(finals)==1
            assert finals[0]['parameters'][0]['output_topic']==('/cmd_vel' if motion else '/test/foundation/cmd_vel')
            assert finals[0]['executable']==('lease_guard_controlled' if motion else 'lease_guard_preview')
        profiles.append(dict(backend=backend,motion_configuration=motion,scan_output=scan_output,
                             final_executable=finals[0]['executable'] if finals else None))
    # Check installed mapping/exploration launch imports and argument assembly,
    # without invoking their OpaqueFunctions (which would prepare devices).
    for package,file in (('rosdemo_mapping','mapping.launch.py'),('rosdemo_mapping','localization.launch.py'),
                         ('rosdemo_exploration','bringup.launch.py')):
        description=load(Path(get_package_share_directory(package))/'launch'/file).generate_launch_description()
        assert description.entities
    result=dict(schema_version=1,passed=True,scope='installed_launch_construction_only',profiles=profiles,
                launch_executed=False,ros_nodes_started=False,motion_submitted=False,hardware_verified=False)
    (output/'report.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();run(args.output);print(args.output/'report.json')
