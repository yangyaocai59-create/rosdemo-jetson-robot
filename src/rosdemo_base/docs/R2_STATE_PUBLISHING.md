# Stage R2: ROS state publishing

## Scope and safety boundary

R2 converts the four read-only protocol-v1 telemetry frames into ROS 2 state
topics. It does not subscribe to `/cmd_vel`, construct `CMD_VELOCITY`, publish
odometry or TF, or implement any motor-level controller. Normal host traffic is
still limited to `CMD_GET_STATUS`; `CMD_STOP` remains safety-only.

## Published topics

| Topic | Type | Source | Nominal rate | QoS |
|---|---|---|---:|---|
| `/joint_states` | `sensor_msgs/msg/JointState` | `WHEEL_STATE` | 20 Hz | reliable, depth 10 |
| `/imu/data_raw` | `sensor_msgs/msg/Imu` | valid `IMU_STATE` | 100 Hz | SensorDataQoS |
| `/battery_state` | `sensor_msgs/msg/BatteryState` | `BATTERY_STATE` | 2 Hz | reliable, depth 10 |
| `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | all telemetry | 1 Hz | reliable, depth 10 |

Repeated samples produced by the immediate GET_STATUS response are suppressed by
their MCU timestamp before publication.

## Mapping rules

- Wheel order is protocol-defined LF, LR, RF, RR. The first wheel sample of every
  USB session is saved as the local joint-position origin. Position is relative
  count times `2*pi/counts_per_revolution`; velocity is filtered counts/s times
  the same scale. A reconnect resets the local origin.
- IMU acceleration and angular velocity are divided by 1000 to obtain m/s^2 and
  rad/s. Orientation is unavailable: the quaternion is identity and
  `orientation_covariance[0]` is `-1`. Invalid IMU samples are not published.
- Battery voltage is the measured post-DC-DC motor bus. No battery percentage,
  current, capacity, temperature, chemistry, or charging state is invented.
- The first synchronized MCU timestamp anchors ROS time. Unsigned 32-bit
  millisecond differences preserve sample spacing and handle MCU timestamp wrap.
  Every reconnect creates a new mapper.
- Diagnostics report connection/session state, receive rates, host and MCU
  protocol counters, chassis runtime state, motor-bus monitor state, and IMU
  validity/bias. The current `MONITOR_ONLY` battery state and missing gyro-bias
  flag are reported as WARN, not hidden.

## Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `wheels.counts_per_revolution` | `1560.0` | Fixed encoder counts per wheel revolution from the handoff |
| `wheels.joint_names` | LF, LR, RF, RR names | Must contain four unique nonempty names |
| `frames.imu` | `imu_link` | Frame for `/imu/data_raw` |
| `frames.battery` | `base_link` | Frame for `/battery_state` |
| `battery.location` | `motor_bus_after_dc_dc` | Explicitly identifies the measured rail |

Transport and protocol parameters remain documented in `R1_READ_ONLY.md`.

## Acceptance plan

1. Run all conversion, timestamp, protocol, PTY transport, and session tests.
2. Activate the lifecycle node against the stable STM32 by-id path while the
   chassis is stationary.
3. Verify exactly the four R2 topics exist with the expected message types and
   approximate rates.
4. Check monotonically increasing ROS stamps, four unique joint names, zero
   initial joint position, SI-unit IMU values, orientation-unavailable marker,
   and motor-bus voltage with unknown SOC.
5. Confirm diagnostics are OK for connection/protocol/chassis/telemetry, WARN for
   the known motor-bus `MONITOR_ONLY` state and missing IMU bias, and contain no
   growing error counters.
6. Confirm the node has no `/cmd_vel` subscription and the chassis remains IDLE
   with zero requested and measured wheel velocities.
7. Deactivate and stop the node. Do not proceed to R3 automatically.

## Hardware acceptance result (2026-09-24)

R2 passed against the battery-powered STM32 through the stable by-id device.

- The lifecycle node configured, activated, synchronized, deactivated, and
  stopped successfully. After deactivation, `/joint_states` produced no message
  during a two-second observation window.
- Node introspection showed the four intended publishers and no `/cmd_vel`
  subscription. The only non-driver subscription was ROS parameter events.
- Measured ROS publication rates were `/joint_states` 20.0 Hz,
  `/imu/data_raw` approximately 100 Hz, `/battery_state` approximately 2.5 Hz,
  and `/diagnostics` approximately 1.0 Hz. The battery rate includes immediate
  replies to the 800 ms GET_STATUS keepalive in addition to periodic 2 Hz data.
- Runtime QoS was reliable/volatile for joint states, battery, and diagnostics,
  and best-effort/volatile SensorDataQoS for IMU.
- Joint names were LF, LR, RF, RR in protocol order. Initial positions and all
  stationary velocities were zero.
- The IMU message used `imu_link`, identity quaternion with
  `orientation_covariance[0] = -1`, and SI-unit acceleration/angular velocity.
- The battery message used `base_link`, reported about 11.561 V, identified the
  location as `motor_bus_after_dc_dc`, and left SOC/current/capacity/temperature
  unknown rather than inventing battery information.
- Connection, telemetry, protocol, and chassis diagnostics were OK. Motor-bus
  `MONITOR_ONLY` and missing runtime gyro bias were WARN as designed.
- Host CRC/version/length/discarded-byte, malformed, unexpected, and timestamp
  regression counters remained zero. MCU CRC, RX-overflow, and TX-drop counters
  also remained zero.
- The controller remained IDLE with zero requested velocity and zero wheel speed
  throughout. No motion command path was present or exercised.

The driver and serial port were closed after acceptance. R3 was not started.
