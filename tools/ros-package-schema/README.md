# Offline package manifest validation

The XSD files are an unmodified snapshot of the official ROS package format 3
schemas from https://github.com/ros-infrastructure/rep/tree/master/xsd.
The XML catalog maps the upstream HTTP schema URI to these local files, keeping
schema validation enabled when the ROS download site cannot be reached.

Run from the workspace root:

```bash
export XML_CATALOG_FILES="$PWD/tools/ros-package-schema/catalog.xml"
colcon test --packages-select rosdemo_base rosdemo_description
colcon test-result --verbose
```
