# rosdemo_localization

Staged planar state estimation for the rosDemo chassis.

## Jetson migration status

The working directory on this Jetson is `/home/jetson/rosdemo_jetson_ws`.
The September acceptance results and service ownership descriptions below are
historical records from the previous computer. They are not Jetson acceptance.
Manual authoritative switchover on this Jetson passed on 2026-10-12.
`localized_base_release.launch.py` is the accepted manual entry point;
systemd startup and navigation remain outside the completed acceptance.

As of 2026-10-14, this Jetson uses the SPI MPU6500 with STM32 0.14.2.
Read-only decoding, SI conversion, restored-bias gating, five raised-wheel
starts/stops and two more after a complete STM32 power cycle passed.
`bias=1, cal_result=0` is a normal restored state: no automatic recalibration
or second gyro-bias subtraction is required. The production ROS code was retained.
Residual stationary yaw drift remains; ground turning and long-term heading
accuracy with the MPU6500 have not been accepted. Test nodes are stopped.
Evidence and commands are in
[`docs/JETSON_MPU6500_ACCEPTANCE_2026-10-14.md`](docs/JETSON_MPU6500_ACCEPTANCE_2026-10-14.md).
Earlier MPU6050 measurements below remain historical evidence.

One Jetson reboot and one complete vehicle power-loss recovery passed
separate acceptance, without recalibrating the IMU during either test. Details are in
[`docs/JETSON_REBOOT_ACCEPTANCE_2026-10-12.md`](docs/JETSON_REBOOT_ACCEPTANCE_2026-10-12.md).

The actual commands, calibration gate checks, repeated starts/stops, restart,
and sole `/odom`/TF ownership proofs are recorded in
[`docs/JETSON_AUTHORITATIVE_ACCEPTANCE_2026-10-12.md`](docs/JETSON_AUTHORITATIVE_ACCEPTANCE_2026-10-12.md).

The subsequent 10-minute covariance check found an unobserved lateral-velocity
state growing without bound. Both current EKF configurations now also fuse the
wheel message's zero lateral velocity with its existing nonzero variance as a
nonholonomic constraint. A fresh 600-second run confirmed bounded lateral
velocity variance and unchanged sole odometry/TF ownership. Gyro yaw drift
remains. Three 80 cm pairs were measured, but scale errors were inconsistent,
so wheel geometry was retained. The last four starts/stops passed; an earlier
stationary encoder-count change without operator contact remains unresolved.
Results and limitations are in
[`docs/JETSON_STABILITY_10MIN_2026-10-12.md`](docs/JETSON_STABILITY_10MIN_2026-10-12.md).

The Jetson stationary and ground-motion shadow results are recorded in
[`docs/JETSON_SHADOW_ACCEPTANCE_2026-10-11.md`](docs/JETSON_SHADOW_ACCEPTANCE_2026-10-11.md).
They passed the short-term checks before the separate manual authoritative acceptance.

Build locally with a fresh CMake cache:

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
colcon build --packages-select rosdemo_localization --symlink-install --cmake-clean-cache
source install/setup.bash
```

For shadow revalidation, first stop the authoritative launch, then run exactly
one existing base driver and the shadow EKF. The shadow EKF
does not start a base driver. Check `/diagnostics` for a valid calibrated gyro
bias before measuring yaw drift. Current STM32 0.14.2 restores saved MPU6500
bias after reset; an absent current-session calibration result does not require
recalibration when the restored bias is valid.

The authoritative launch now takes a required `device:=...` argument. Its
service file is a template for this Jetson; migration does not install or enable
it. Instructions in the historical authoritative sections are for later review.

The initial launch is deliberately non-authoritative: it subscribes to the
existing `/odom` and calibrated `/imu/data_raw`, publishes
`/odometry/filtered_shadow`, and publishes no TF. The accepted base driver keeps
ownership of `odom -> base_footprint` until stationary and ground-motion fusion
validation pass. Raised-wheel rotation alone cannot validate gyro yaw because
the chassis does not rotate.

The current configuration fuses wheel-derived forward velocity, the soft zero
lateral-velocity constraint, and the current MPU6500 z-axis angular velocity.
Yaw rate comes from the gyro in this stage; wheel yaw
is retained for comparison during ground turns. Encoder-integrated pose is
not fused together with velocity from the same encoders. IMU orientation and
linear acceleration are also not used.

Run shadow validation with:

```bash
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 launch rosdemo_localization ekf_shadow.launch.py
```

USB CDC gyro calibration and the full shadow test matrix passed before the
authoritative ownership switchover described below.

## Shadow validation (2026-09-25)

With the MPU6050 boot-time gyro bias applied, the non-authoritative EKF passed
the initial stationary and manual-turn checks:

- 25 s stationary: exactly 50 Hz, zero position/linear-velocity drift, and
  0.127 deg yaw drift.
- Manual counter-clockwise turn: raw gyro integration +93.53 deg, filtered
  odometry +93.65 deg.
- Manual clockwise return: raw gyro integration -90.94 deg, filtered odometry
  -91.08 deg.
- `robot_localization` diagnostics reported OK throughout.

These results validate axis direction, angular scale, timing, and short-term
filter tracking. They do not yet authorize replacing the accepted `/odom` or
`odom -> base_footprint` output. The current gyro calibration is RAM-only and
must be repeated after an STM32 power cycle, so automatic startup remains an
open requirement.

The ground-motion shadow tests also passed on 2026-09-25:

- Forward at 0.04 m/s for 2 s: wheel odometry 0.08607 m and filtered odometry
  0.08613 m; filtered yaw changed -0.0034 deg.
- Reverse at -0.04 m/s for 2 s: wheel odometry 0.08826 m and filtered odometry
  0.08807 m; filtered yaw changed -0.0216 deg.
- Counter-clockwise at 0.38 rad/s for 2 s: wheel yaw +28.08 deg, gyro
  integration +25.64 deg, and filtered yaw +25.58 deg.
- Clockwise at -0.38 rad/s for 2 s: wheel yaw -27.54 deg, gyro integration
  -26.91 deg, and filtered yaw -27.06 deg.
- Every trial ended in IDLE with a zero requested velocity, no chassis fault,
  no protocol error, and healthy filter diagnostics. The operator observed
  smooth motion, normal wheels, and no visible displacement of the rotation
  center.

The one larger wheel/gyro difference in the short counter-clockwise trial did
not repeat in the clockwise trial. It is retained as a measurement rather than
used to change the accepted 0.395 m effective odometry track width; a longer,
repeated calibration would be required before changing that parameter.

## USB-calibrated shadow revalidation (2026-09-25)

After the firmware USB calibration delivery was accepted, `rosdemo_base`
successfully invoked `CMD_CALIBRATE_IMU (0x05)` through the guarded
`/rosdemo_base_driver/calibrate_imu` service. The observed state transition was
`0x05` (READY, no bias) to `0x0D` (calibration active) to `0x37` (valid bias and
successful result). No nonzero command was sent during calibration.

The resulting IMU then passed a fresh non-authoritative shadow matrix:

- 30.56 s stationary: IMU 100.022 Hz, EKF 50.000 Hz, wheel odometry 20.000 Hz,
  zero position drift, raw gyro integration -0.684 deg, and filtered yaw
  -0.683 deg. The residual mean yaw rate was -0.000390 rad/s with a 0.000616
  rad/s standard deviation. Filter diagnostics remained OK.
- Forward at 0.04 m/s for 2 s: wheel distance 0.08571 m, filtered distance
  0.08544 m, and filtered yaw change -0.023 deg. The operator confirmed smooth
  straight travel with four normal wheels and no visible deviation.
- Counter-clockwise at 0.38 rad/s for 2 s: wheel yaw +26.29 deg, raw gyro
  integration +24.85 deg, filtered yaw +24.82 deg, and estimated center
  displacement 3.6 mm. The operator confirmed correct, smooth rotation.
- Clockwise at -0.38 rad/s for 2 s: wheel yaw -27.48 deg, raw gyro integration
  -27.82 deg, filtered yaw -27.77 deg, and estimated center displacement 1.2
  mm. The operator confirmed a smooth return with no visible center movement.
- Every motion ended in firmware IDLE with zero requested and measured wheel
  speeds, no fault, and no protocol error.

The roughly -1.37 deg/min stationary yaw drift is retained as a limitation of
the temporary MPU6050 and is acceptable for this short-term validation. It is
not a reason to hard-code a correction and must be re-characterized when the
final IMU is fitted.

The firmware request that led to the delivered feature remains recorded in
[`docs/STM32_IMU_USB_CALIBRATION_HANDOFF.md`](docs/STM32_IMU_USB_CALIBRATION_HANDOFF.md).
The STM32 source remains outside this ROS workspace and was not modified here.

The follow-up firmware requirement for retaining a successful gyro bias across
complete vehicle power cycles is specified in
[`docs/STM32_IMU_BIAS_FLASH_PERSISTENCE_HANDOFF.md`](docs/STM32_IMU_BIAS_FLASH_PERSISTENCE_HANDOFF.md).
It explains the operational reason, backward-compatible behavior, atomic Flash
record design, invalidation rules, and acceptance matrix. No STM32 source was
modified while producing that handoff.

The delivered Debug firmware subsequently passed explicit calibration,
complete-power-loss restoration, protocol-safety, and stationary-quality
acceptance. Results and the remaining requirement to regenerate the stale
Release artifact are recorded in
[`docs/STM32_IMU_BIAS_FLASH_PERSISTENCE_ACCEPTANCE.md`](docs/STM32_IMU_BIAS_FLASH_PERSISTENCE_ACCEPTANCE.md).

## Authoritative release

`localized_base_release.launch.py` is the accepted release launch for EKF
ownership. It includes the base release launch with three explicit
overrides:

- raw wheel odometry is remapped from `/odom` to `/wheel/odometry`;
- the base driver's `odom -> base_footprint` broadcaster is disabled;
- motion is inhibited until the current STM32 session reports an IMU that is
  READY, valid, initialized, bias-valid, and not calibrating.

The authoritative EKF consumes `/wheel/odometry` and `/imu/data_raw`, publishes
the only `/odom`, and owns `odom -> base_footprint`. The legacy launch and
`rosdemo-base.service` remain installed as the rollback path.

Manual candidate launch (never run alongside `rosdemo-base.service`):

```bash
sudo systemctl stop rosdemo-base.service
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 launch rosdemo_localization localized_base_release.launch.py device:="/dev/serial/by-id/<verified-ID>"
```

After any STM32 reset, call the explicit calibration service while stationary:

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```

Until that service succeeds, the candidate still publishes state for diagnosis
but refuses all `/cmd_vel` motion. It never calibrates silently at startup.

### Acceptance and persistent startup (2026-09-25)

The authoritative configuration passed manual and persistent-service
acceptance:

- `/odom` had exactly one publisher, `rosdemo_ekf`;
- `/wheel/odometry` had exactly one publisher, `rosdemo_base_driver`, and the
  EKF was its subscriber;
- the base driver had `publish_tf=false`, while the EKF exclusively published
  `odom -> base_footprint`;
- 10.5 s stationary observation showed 50 Hz filtered odometry, zero position
  drift, and -0.216 deg yaw change;
- forward motion at 0.04 m/s for 2 s produced 0.08661 m in official `/odom`,
  0.08672 m in wheel odometry, and 0.08661 m in TF. The operator confirmed
  smooth, straight motion with no wheel anomaly;
- a service restart left the chassis IDLE with zero requested speed, did not
  replay an old command, and restored the same single-publisher ownership;
- after restart, diagnostics reported a synchronized USB session, calibrated
  IMU, healthy telemetry, zero CRC/overflow/drop counters, and no chassis
  fault.

Persistent startup now uses `rosdemo-localized-base.service`:

```bash
systemctl is-enabled rosdemo-localized-base.service
systemctl is-active rosdemo-localized-base.service
```

The expected results are `enabled` and `active`. The old
`rosdemo-base.service` must remain disabled while this service is active.

### Rollback

Stop the authoritative service before enabling the legacy one; the two must
never run together:

```bash
sudo systemctl disable --now rosdemo-localized-base.service
sudo systemctl enable --now rosdemo-base.service
```

To return to the authoritative release later:

```bash
sudo systemctl disable --now rosdemo-base.service
sudo systemctl enable --now rosdemo-localized-base.service
```

Because the gyro bias is RAM-only, an STM32 power cycle or reset requires a
new stationary calibration before motion is accepted:

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```
