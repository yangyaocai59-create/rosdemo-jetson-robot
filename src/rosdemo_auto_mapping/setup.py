from setuptools import setup
from glob import glob
setup(name='rosdemo_auto_mapping',version='0.2.9',packages=['rosdemo_auto_mapping'],
 data_files=[('share/ament_index/resource_index/packages',['resource/rosdemo_auto_mapping']),
 ('share/rosdemo_auto_mapping',['package.xml','README.md']),
 ('share/rosdemo_auto_mapping/config',glob('config/*.yaml')),
 ('share/rosdemo_auto_mapping/rviz',glob('rviz/*.rviz')),
 ('share/rosdemo_auto_mapping/launch',glob('launch/*.launch.py')),
 ('share/rosdemo_auto_mapping/core/framework',['../../tools/framework/'+name for name in (
     'errors.py','authority_protocol.py','navigation_observation.py','mapping_execution.py','execution_health.py','mapping_result.py')]),
 ('share/rosdemo_auto_mapping/core/skills',['../../tools/skills/'+name for name in (
     'navigation_goal.py','navigation_transport.py')])],
 install_requires=['setuptools'],zip_safe=True,maintainer='Yang',maintainer_email='yang@todo.todo',
 description='Closed-room frontier mapping sessions',license='Apache-2.0',
 entry_points={'console_scripts':['room_mapper=rosdemo_auto_mapping.node:main','room_mapping=rosdemo_auto_mapping.cli:main',
     'room_mapper_managed=rosdemo_auto_mapping.managed_executor:main']})
