from setuptools import setup

package = 'rosdemo_skill_bridge'
setup(name=package, version='0.1.0', packages=[package],
      data_files=[('share/ament_index/resource_index/packages', ['resource/'+package]),
                  ('share/'+package, ['package.xml'])],
      install_requires=['setuptools'], zip_safe=True,
      maintainer='rosdemo', maintainer_email='maintainer@example.com',
      description='Opt-in action adapter for the existing task manager',
      license='Apache-2.0',
      entry_points={'console_scripts': ['task_action_bridge = rosdemo_skill_bridge.server:main']})
