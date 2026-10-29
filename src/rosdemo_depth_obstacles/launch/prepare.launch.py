"""Processing only: no camera, TF mount, costmap, controller or base launch."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('enabled', default_value='false'),
        DeclareLaunchArgument('mounting_confirmed', default_value='false'),
        DeclareLaunchArgument('publish_clearing', default_value='false'),
        Node(package='rosdemo_depth_obstacles', executable='depth_obstacles.py',
             name='depth_obstacles', output='screen', parameters=[
                 PathJoinSubstitution([FindPackageShare('rosdemo_depth_obstacles'),
                                       'config', 'filter.yaml']),
                 {key: ParameterValue(LaunchConfiguration(key), value_type=bool)
                  for key in ('enabled', 'mounting_confirmed', 'publish_clearing')}],
             additional_env={'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1'}),
    ])
