# rosdemo_description

For this Jetson deployment, run RViz on the PC only. Jetson retains the existing
robot_state_publisher for TF and robot_description. Use `rviz/jetson_remote.rviz`
on the PC; network settings and commands are in
[the PC RViz guide](../../docs/PC_RVIZ_2026-10-13.md).
The launch examples below are reference tools, not a request to render on Jetson.

Measured geometric description and RViz assets for the rosDemo four-wheel
differential chassis.

The current model uses primitive box/cylinder geometry so dimensions stay easy
to audit and change. It includes visual and collision geometry but deliberately
emits no dynamics in its default mode. The explicit xacro argument
`simulation:=true` adds provisional S0 mass and inertia values for Gazebo only;
they are documented in `rosdemo_simulation` and must not be treated as measured
hardware parameters.

The operator updated the lidar translation on 2026-10-27:
`base_link -> imu_link` is `(0, 0, 0.140)` m, and
`imu_link -> laser` is `(0.080, 0, 0.055)` m. Rotations are retained:
IMU roll/pitch/yaw zero, lidar roll/pitch zero and yaw pi (USB facing rear).
The composed `base_link -> laser` translation is `(0.080, 0, 0.195)` m.
With the model's 32.5 mm wheel radius, the configured IMU and laser heights
above `base_footprint` are 172.5 mm and 227.5 mm respectively; these are
derived model values, not additional ground-height measurements.
The operator also supplied the D455 mounting position relative to `base_link`
as `(0.150, 0, 0.105)` m on 2026-10-27 after fixing the bracket and raising
the camera by 20 mm (derived ground height 137.5 mm).
The operator confirmed that this is the housing center, not a lens center;
the camera faces forward, upright and level (housing roll/pitch/yaw all zero).
The model publishes `base_link -> camera_housing_center -> camera_link`.
The nominal housing-to-camera_link translation is `(0.00835, 0.0475, 0)` m:
the installed official `_d455.urdf.xacro` gives 26 mm housing depth, a depth
origin 4.55 mm behind glass, glass 0.10 mm behind the front plate, and a left
IR axis 47.5 mm left of the housing midline. Thus base_link -> camera_link is
`(0.15835, 0.0475, 0.105)` m, with zero mounting rotation. This mechanical
estimate still needs physical pointcloud alignment validation.
The RealSense driver owns internal calibrated optical transforms; do not
publish duplicates. Model options are `camera_enabled:=false`,
`camera_housing_xyz:="x y z"`, `camera_housing_rpy:="roll pitch yaw"`.
Real camera mounting is omitted in simulation mode. The D455 driver must use
the matching default `camera_link` root. Depth obstacle fusion remains disabled.
The previous mounting and direction checks remain historical evidence in
[`JETSON_MOUNTING_2026-10-13.md`](../rosdemo_lidar/JETSON_MOUNTING_2026-10-13.md).

The existing `robot_state_publisher` owns `imu_link -> laser`. Do not also launch
a static transform publisher for `laser`. Starting the model does not start the
lidar driver. The real scan frame is omitted with `simulation:=true`; standalone
xacro overrides are `lidar_enabled:=false`, `lidar_xyz:="x y z"` and
`lidar_rpy:="roll pitch yaw"` (metres/radians). These are xacro arguments, not
arguments exposed by the current base/display launch files.

With the base driver already running (manual launch or optional systemd service),
open only RViz:

```bash
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 launch rosdemo_description rviz.launch.py
```

For standalone stationary model inspection, stop any running base launch to
avoid duplicate `robot_state_publisher` and `/joint_states` publishers. If an
optional systemd service is active, stop it first. Then run:

```bash
ros2 launch rosdemo_description display.launch.py
```

If you stopped an installed systemd service, restore it afterwards with:

```bash
sudo systemctl start rosdemo-base.service
```

Gazebo work belongs in the separate `rosdemo_simulation` package. Its S0 model
is passive and contains no drive plugin. Before simulation dynamics are treated
as representative, measure the complete robot mass, chassis center of mass and
wheel masses, then validate contact, friction and actuator parameters against
hardware.
