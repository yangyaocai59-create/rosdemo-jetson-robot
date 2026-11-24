from setuptools import setup

package = 'rosdemo_motion_guard'
core_files = ['authority_protocol.py', 'authority_ipc.py', 'motion_authority.py', 'handoff.py',
              'navigation_source.py', 'navigation_ingress.py']
setup(name=package, version='0.2.0', packages=[package],
      data_files=[('share/ament_index/resource_index/packages', ['resource/'+package]),
                  ('share/'+package, ['package.xml']),
                  ('share/'+package+'/core/framework', ['../../tools/framework/'+name for name in core_files]),
                  ('share/'+package+'/launch', ['launch/preview.launch.py'])],
      install_requires=['setuptools'], zip_safe=False,
      maintainer='rosdemo', maintainer_email='maintainer@example.com',
      description='Explicit isolated preview of final motion lease gating', license='Apache-2.0',
      entry_points={'console_scripts': ['lease_guard_preview = rosdemo_motion_guard.node:main',
                                       'lease_guard_controlled = rosdemo_motion_guard.node:main_controlled']})
