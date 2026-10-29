"""Two isolated static costmaps. No camera driver, TF mount or motion output."""
from pathlib import Path
import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    p = Path(get_package_share_directory('rosdemo_depth_obstacles'))/'config/costmap_preview.yaml'
    params = yaml.safe_load(p.read_text())
    return LaunchDescription([
        Node(package='rosdemo_depth_obstacles', executable='depth_costmap_preview', name='costmap',
             namespace='depth_preview/'+kind, output='screen',
             parameters=[params, {'plugins': plugins}])
        for kind, plugins in [
            ('camera', ['camera_voxels', 'inflation_layer']),
            ('fused', ['lidar_obstacles', 'camera_voxels', 'inflation_layer'])]
    ] + [Node(package='rosdemo_depth_obstacles', executable='activate_preview.py',
              output='screen')])
