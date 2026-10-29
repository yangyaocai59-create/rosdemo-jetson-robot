"""Static model + two sensors, without base, odometry, navigation or RViz."""
from pathlib import Path
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription, ExecuteProcess
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node


def generate_launch_description():
    here = Path(__file__).resolve().parent
    workspace = here.parent.parent
    def include(pkg, file, args):
        return IncludeLaunchDescription(PythonLaunchDescriptionSource(
            str(Path(get_package_share_directory(pkg))/'launch'/file)),
            launch_arguments=args.items())
    return LaunchDescription([
        include('rosdemo_description', 'display.launch.py', {'use_rviz': 'false'}),
        include('rosdemo_lidar', 'c1.launch.py', {
            'enable_lidar': 'true',
            'serial_port': '/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0'}),
        Node(package='realsense2_camera', executable='realsense2_camera_node',
             namespace='camera', name='d455', output='screen',
             remappings=[('/camera/d455/depth/color/points', '/camera/depth/color/points')],
             parameters=[
                 str(here/'d455.yaml'),
                 str(workspace/'src/rosdemo_depth_obstacles/config/d455_pointcloud_candidate.yaml')]),
        ExecuteProcess(cmd=['/usr/bin/python3', str(here/'cloud_preview.py')], output='screen'),
    ])
