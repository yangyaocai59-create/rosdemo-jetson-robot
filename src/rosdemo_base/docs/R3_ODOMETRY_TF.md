# Stage R3: wheel odometry and base TF

## Scope and safety boundary

R3 consumes the existing read-only `WHEEL_STATE` stream and publishes wheel
odometry. It adds no `/cmd_vel` subscriber and cannot construct
`CMD_VELOCITY`. Normal serial traffic remains `CMD_GET_STATUS` plus safety-only
`CMD_STOP`.

## Confirmed geometry and frames

The initial geometry comes from the STM32 handoff and the user's frame choices:

| Item | Value |
|---|---:|
| encoder counts per wheel revolution | 1560 |
| nominal wheel diameter | 0.065 m |
| nominal track width | 0.210 m |
| front/rear wheel-center distance | 0.180 m |
| `base_footprint -> base_link` | xyz `(0, 0, 0.0325)` m, identity rotation |
| `base_link -> imu_link` | xyz `(0, 0, 0.100)` m, identity rotation |

`base_link` is at the chassis geometric center in the wheel-axle plane.
`base_footprint` is its projection onto the ground. Wheel centers are at
X `+/-0.090` m and Y `+/-0.105` m relative to `base_link`. The IMU translation
is provisional and should be replaced by a measured value when available.

## Odometry mapping

Each unique `WHEEL_STATE` sample produces `/odom` at nominally 20 Hz:

- LF/LR count deltas are averaged into left distance;
- RF/RR count deltas are averaged into right distance;
- distance per count is `pi * wheel_diameter / counts_per_revolution`;
- yaw delta is `(right_delta - left_delta) / track_width`;
- nonzero turns use exact circular-arc integration matching
  `Tools/wheel_odometry_test.py`;
- linear and angular twist use the firmware-filtered counts/s values.

The first sample starts a local count baseline without moving the pose. On USB
reconnect, the driver preserves its current odom pose but establishes a fresh
count baseline, so an MCU reset or counts accumulated while disconnected cannot
create a pose jump. A node/lifecycle restart intentionally starts a new odom
origin at zero. MCU timestamp regression similarly rebuilds time, joint, and
odometry baselines.

Odometry covariance remains zero/uncharacterized in R3. Do not feed this odometry
into localization or navigation until covariance and effective wheel geometry are
measured in R5.

## TF ownership

The driver parameter `publish_tf` defaults to `false` to prevent duplicate TF
publishers. When explicitly set to `true`, the driver owns only:

```text
odom -> base_footprint
```

The installed minimal Xacro is handled by `robot_state_publisher` and owns:

```text
base_footprint -> base_link -> imu_link
                            -> four wheel links
```

All four wheel joint axes are chosen so protocol-positive joint motion represents
physical forward motion. The Xacro contains frame/joint structure only; visual,
collision, and inertial geometry are deliberately deferred until measured data or
CAD is available.

## Parameters

| Parameter | Default | Constraint |
|---|---:|---|
| `geometry.wheel_diameter_m` | `0.065` | finite and positive; calibrate in R5 |
| `geometry.track_width_m` | `0.210` | finite and positive; calibrate in R5 |
| `frames.odom` | `odom` | nonempty and distinct from base footprint |
| `frames.base_footprint` | `base_footprint` | nonempty and distinct from odom |
| `publish_tf` | `false` | enable only when this driver is the sole odom TF owner |

## Launch and lifecycle

The launch file starts the lifecycle driver and `robot_state_publisher`, but does
not automatically activate the driver:

```bash
ros2 launch rosdemo_base base_driver.launch.py \
  device:="/dev/serial/by-id/<verified-device>" publish_tf:=true
ros2 lifecycle set /rosdemo_base_driver configure
ros2 lifecycle set /rosdemo_base_driver activate
```

## Acceptance plan

1. Validate straight, left, right, arc, speed, count-origin, reconnect, and
   odometry-message math offline.
2. Expand Xacro and validate the URDF tree.
3. With the chassis stationary, verify `/odom` at 20 Hz with zero pose/twist and
   matching `odom`/`base_footprint` frame IDs.
4. With `publish_tf=true`, verify a single connected tree from `odom` through
   `base_footprint` and `base_link` to `imu_link` and all wheel links.
5. Confirm `base_footprint -> base_link.z = 0.0325 m` and
   `base_link -> imu_link.z = 0.100 m`.
6. Confirm the node still has no `/cmd_vel` subscription and the STM32 remains
   IDLE with zero requested velocity.
7. Deactivate and stop. Do not perform powered motion or proceed to R4
   automatically.

## Hardware acceptance result (2026-09-24)

R3 was accepted on the battery-powered chassis while stationary. The STM32 USB
CDC cable was absent when the launch first became active, then reinserted while
the node remained running. The stable by-id device path reappeared as
`ttyACM0`, and the driver automatically opened and synchronized the new session.
No old command was replayed and no motion command interface existed.

Observed results after reconnect:

- protocol parser counters remained at zero for CRC, version, length, malformed,
  and unexpected-frame errors;
- receive rates were approximately STATUS 11 Hz, WHEEL 20 Hz, BATTERY 2--3 Hz,
  and IMU 101 Hz;
- STM32 remained IDLE with requested velocity `(0 mm/s, 0 mrad/s)`, and all
  wheel counts and filtered speeds remained zero;
- `/odom` published at approximately 20.05 Hz with frames `odom` and
  `base_footprint`, zero pose, and zero twist;
- `odom -> base_footprint` was the identity transform while stationary;
- `base_footprint -> base_link` measured `(0, 0, 0.0325)` m and
  `base_link -> imu_link` measured `(0, 0, 0.100)` m;
- wheel centers were confirmed at `(0.090, 0.105, 0)`,
  `(-0.090, 0.105, 0)`, `(0.090, -0.105, 0)`, and
  `(-0.090, -0.105, 0)` m relative to `base_link`;
- node introspection showed no `/cmd_vel` subscription;
- lifecycle deactivation completed successfully, attempted the safety STOP, and
  closed DTR; the driver and `robot_state_publisher` then exited cleanly.

This acceptance used only stationary/read-only observations. Powered-motion
direction and scale remain explicitly deferred to the staged R4/R5 procedures.
