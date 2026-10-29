# STM32 IMU runtime calibration service

`rosdemo_base` exposes the firmware protocol-v1 `CMD_CALIBRATE_IMU (0x05)` as:

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```

Before calling the service, place the chassis on a stable, level surface and keep it completely
still for the whole operation (normally about five seconds). The service is accepted only when:

- the lifecycle driver is active and the current USB CDC session is synchronized;
- the STM32 runtime is healthy, the requested velocity is zero, and all four wheel speeds are zero;
- the IMU is valid, initialized, READY, and not already calibrating;
- no fault-clear or other IMU-calibration transaction is active.

The driver inhibits `/cmd_vel`, discards any previous command, sends `CMD_STOP`, and only then sends
the zero-payload calibration command. It continues protocol keepalives while waiting for the ACK,
the calibration-active flag, and a terminal result. The default transaction timeout is 8 seconds
(`imu.calibration_timeout_ms`).

A successful response requires a real inactive-to-active-to-result transition and final IMU flags
indicating valid data, valid gyro bias, initialized service, valid result, and last-success. Motion
detected and bias-range failures are returned as service failures with distinct messages.

On success or failure, the USB protocol session is rebuilt. Motion remains inhibited until the new
session is synchronized, its safety STOP is confirmed, and a fresh `/cmd_vel` arrives. Old velocity
commands are never replayed. USB loss, lifecycle deactivation, process shutdown, or timeout aborts
the service; the existing shutdown/transport-loss STOP path cancels an active firmware calibration.

The service does not persist gyro bias in flash. An STM32 reset therefore requires calibration
again. Check `/diagnostics` for `IMU READY with calibrated gyro bias` after success.
