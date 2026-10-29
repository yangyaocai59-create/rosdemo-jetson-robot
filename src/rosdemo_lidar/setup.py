from setuptools import find_packages, setup

setup(
    name='rosdemo_lidar', version='0.1.1',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/rosdemo_lidar']),
        ('share/rosdemo_lidar', ['package.xml', 'README.md']),
        ('share/rosdemo_lidar/launch', ['launch/c1.launch.py']),
        ('share/rosdemo_lidar/scripts', ['scripts/verify_usb_recovery.py']),
    ],
    install_requires=['setuptools'], zip_safe=True,
    maintainer='yang', maintainer_email='yang@todo.todo',
    description='Opt-in real C1 driver supervision and fresh scan forwarding.',
    license='Apache-2.0', tests_require=['pytest'],
    entry_points={'console_scripts': [
        'c1_supervisor = rosdemo_lidar.supervisor:main',
    ]},
)
