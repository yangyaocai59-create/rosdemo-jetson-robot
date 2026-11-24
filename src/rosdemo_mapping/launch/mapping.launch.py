"""Start SLAM only; use the existing chassis, EKF, model and lidar launches."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription,OpaqueFunction,GroupAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare
from launch_ros.actions import SetRemap


def generate_launch_description():
    params = PathJoinSubstitution([
        FindPackageShare('rosdemo_mapping'), 'config', 'mapper.yaml'])
    official_launch = PathJoinSubstitution([
        FindPackageShare('slam_toolbox'), 'launch', 'online_async_launch.py'])
    def launch_slam(context):
        prefix=LaunchConfiguration('localization_private_prefix',default='').perform(context)
        rules=[]
        if prefix:
            from rosdemo_localization_context.endpoints import native_remappings
            rules=[SetRemap(src=public,dst=private) for public,private in native_remappings(prefix)]
        return [GroupAction(actions=[*rules,IncludeLaunchDescription(
            PythonLaunchDescriptionSource(official_launch),launch_arguments={
                'slam_params_file':LaunchConfiguration('slam_params_file'),'use_sim_time':'false'}.items())])]
    return LaunchDescription([
        DeclareLaunchArgument(
            'slam_params_file', default_value=params,
            description='SLAM parameters for the real chassis'),
        DeclareLaunchArgument('localization_private_prefix',default_value=''),
        OpaqueFunction(function=launch_slam),
    ])
