from setuptools import setup
package='rosdemo_localization_context'
setup(name=package, version='0.1.0', packages=[package],
      data_files=[('share/ament_index/resource_index/packages',['resource/'+package]),
                  ('share/'+package,['package.xml'])],
      install_requires=['setuptools'], zip_safe=False,
      maintainer='rosdemo', maintainer_email='maintainer@example.com',
      description='Controlled localization callback boundary; no automatic native ROS forwarding',
      license='Apache-2.0')
