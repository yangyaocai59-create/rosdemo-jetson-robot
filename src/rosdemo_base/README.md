# rosdemo_base

ROS 2 Humble host driver components for the rosDemo four-wheel differential chassis.

Optional full-rate wheel evidence logging is documented in
[WHEEL_RAW_CAPTURE.md](docs/WHEEL_RAW_CAPTURE.md). It is disabled by default.

The 2026-10-19 host fix separates ROS telemetry/report output from serial I/O.
STATUS remains limited to 300 ms; output failure, overflow or excessive age also
inhibits motion until a new USB session. See
[the cause, tests and acceptance limits](docs/ROS_STATUS_TIMEOUT_FIX_2026-10-19.md).

## Jetson migration

The current workspace is `/home/jetson/rosdemo_jetson_ws`. The acceptance records
below describe the original machine and firmware; they are historical records,
not hardware acceptance on this Jetson. This driver requires the matching STM32
USB CDC protocol v1 firmware. Confirm encoder counts, wheel geometry and device
identity against the actual chassis before using its odometry.

For STM32 firmware `v0.16.0` the release configuration requests precise IMU
RAW v2 (`0x86`) by default. The signed bias fields are milli-RAW and are
converted once in the ROS driver. See `docs/IMU_RAW_V2_ROS_ACCEPTANCE_2026-10-17.md`
for the protocol, tests, and current hardware evidence. Older firmware that
rejects stream mode 2 remains motion-inhibited rather than silently falling
back to a different bias interpretation.

The release launch now requires an explicit `device:=...` argument. See the
workspace README for the manual keyboard-control workflow. Systemd installation
is optional; its template uses user `jetson` and requires `/etc/rosdemo-base.env`
containing `ROSDEMO_DEVICE=/dev/serial/by-id/<verified-ID>`. No service is installed
or enabled by building these packages.


The current implementation includes the Stage R0 protocol library, Stage R1
USB CDC transport, Stage R2 ROS state publishers, Stage R3 wheel odometry/base
TF, and the Stage R4 safe `/cmd_vel` path. R4 passed lifted-wheel hardware
acceptance on 2026-09-24. Stage R5 ground calibration passed on 2026-09-25 on
ceramic tile with a retained 0.065 m wheel diameter and a 0.395 m effective
track width for ROS odometry. Stage R6.0 offline safety hardening passed on
2026-09-25; no hardware was accessed. R6.1 stationary endurance, USB reconnect,
STM32 reset, and ROS-process restart checks also passed on 2026-09-25. R6.2 and
its raised-wheel safety matrix passed on 2026-09-25 with the user-requested
E-stop test exception. R6.3 release packaging, stationary release-launch checks,
the final low-speed ground matrix, and initial systemd `enable --now` startup
passed on 2026-09-25. R6 is accepted with two user-approved, explicitly untested
exceptions: physical E-stop operation and real host reboot/autostart behavior.
The bounded keyboard teleoperation node passed raised-wheel hardware acceptance
on 2026-09-25, including forward, reverse, both rotations, watchdog stopping,
and clean Ctrl-C shutdown.
The development launch file does not automatically configure or activate the
lifecycle driver; the separate release launch performs a single
configure/activate sequence.

See `docs/R0_DESIGN.md` for the staged architecture and `docs/R1_READ_ONLY.md` for
the R1 runbook and hardware acceptance checklist. See `docs/R2_STATE_PUBLISHING.md`
for state topic mappings and `docs/R3_ODOMETRY_TF.md` for odometry/TF ownership.
See `docs/R4_SAFE_CONTROL.md` before enabling motion; its lifted-wheel procedure
and conservative first-run limits are mandatory. See `docs/R5_CALIBRATION.md`
for the ground-test safety boundary, measurement sequence, and calibration math.
See `docs/R6_STABILITY_RELEASE.md` for the R6 safety gates and acceptance plan.
See `docs/KEYBOARD_TELEOP.md` for the bounded keyboard controller, controls,
watchdogs, and first-run procedure.
See `docs/IMU_CALIBRATION.md` for the guarded STM32 runtime gyro-calibration
service, eligibility rules, failure handling, and command-line usage.

Robot geometry and RViz assets now live in the separate `rosdemo_description`
package. Both base launch files consume that package's Xacro model; the older
minimal URDF in this package remains only as an R3 historical reference.

The accepted release configuration can be started manually, while stationary
and with no other driver instance running, using:

```bash
source /opt/ros/humble/setup.bash
source install/setup.bash
ros2 launch rosdemo_base base_driver_release.launch.py device:="/dev/serial/by-id/<verified-ID>"
```

The packaged systemd unit is an installation artifact, not an automatically
enabled service. Review the R6 document before installing it.

Build and test from the workspace root:

```bash
source /opt/ros/humble/setup.bash
colcon build --packages-up-to rosdemo_base
colcon test --packages-select rosdemo_base --event-handlers console_direct+
colcon test-result --verbose
```
