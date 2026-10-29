# Stage R6: stability and release acceptance

R6 validates failure behavior and prepares a repeatable release configuration.
It remains limited to the base driver, odometry, base TF, safe control, and
stability acceptance. SLAM, Nav2, lidar, localization, and autonomous navigation
are explicitly outside this stage.

## R6.0 offline safety hardening

Completed on 2026-09-25 without opening a real serial device or sending a motion
command.

The lifecycle driver exposes `/rosdemo_base_driver/clear_fault` as a restricted
`std_srvs/srv/Trigger` service. It is not a general reset mechanism. The request
is accepted only when all of the following are true:

- the lifecycle node is active and the current USB session is synchronized;
- STM32 reports a software `FAULT`, not an active or latched E-stop;
- requested chassis velocity and all four reported wheel speeds are zero;
- firmware diagnostics and the motor controller do not own the motor path;
- USB, DTR, and watchdog health flags are ready.

The ROS service callback never accesses the serial port. It submits a request to
the driver's sole serial worker. When synchronized telemetry already proves a
software-faulted chassis is fully stopped, the worker deliberately withholds
`CMD_STOP` and sends `CMD_CLEAR_FAULT` directly. This matters because firmware
`CMD_STOP` transitions a software FAULT to IDLE and would otherwise consume the
state that the restricted clear transaction is intended to verify. For every
other unsafe, timeout, disconnect, deactivate, and shutdown path, the normal
STOP behavior remains unchanged. Success requires both a matching successful
ACK and a later fault-free, IDLE, fully stopped STATUS. Rejected ACKs, timeouts,
transport loss, lifecycle deactivation, or an unsafe STATUS fail the transaction
with motion inhibited.

After a successful clear, the driver closes and rebuilds the USB session. The
velocity gate destroys its cached command at inhibition and again at session
start. Motion is not enabled until the new session is synchronized and reports a
safe stop, and even then a new post-reconnect `/cmd_vel` is mandatory. Old speed
commands can therefore neither resume nor replay.

Diagnostics and periodic STATUS logs include readable runtime-state,
runtime-fault, controller-fault, and stop-reason names in addition to their raw
numeric values. Diagnostic key/value output also exposes the E-stop and
health-fault latch bits separately.

`command.fault_clear_timeout_ms` controls the ACK/STATUS confirmation deadline.
Its default is 1500 ms and its accepted range is 500..5000 ms.

Offline acceptance result:

- build: passed;
- protocol/session/fault-recovery/command/odometry/message gtests: passed;
- ROS linters: passed;
- real serial opened: no;
- motor command sent: no.

## R6.1 stationary communication endurance

Keep the chassis on battery power and stationary. Do not publish `/cmd_vel`.

1. Run the active driver for at least 30 minutes.
2. Record STATUS, WHEEL_STATE, BATTERY_STATE, and IMU_STATE receive rates.
3. Confirm parser CRC/length/version errors, RX overflow, and TX drop counters do
   not grow under a healthy cable.
4. Unplug and reconnect USB several times; confirm automatic reconnection and no
   movement.
5. Reset STM32 and restart the ROS process separately; confirm recovery and no
   stale command replay.

### Short endurance record — 2026-09-25

The user accepted a 10-minute stationary run in place of the initially proposed
30-minute run for this iteration. The chassis used battery power and the stable
STM32 `/dev/serial/by-id/...` path. No `/cmd_vel` was published.

- interval: 12:21:08..12:31:25 Asia/Shanghai;
- final valid host frames: 81592;
- observed rates: STATUS 11.2 Hz, WHEEL_STATE 20.0 Hz, BATTERY_STATE 2.5 Hz,
  IMU_STATE 101.0 Hz;
- host CRC/version/length/rejected-ACK/malformed/unexpected counts: all zero;
- timestamp regressions: zero;
- MCU protocol CRC, RX overflow, and TX drop counts: all zero;
- runtime remained fault-free IDLE with zero requested velocity;
- all wheel counts and reported wheel speeds remained zero;
- observed motor-bus voltage: approximately 10.97 V;
- disconnects or session rebuilds during the interval: none;
- shutdown: lifecycle deactivate sent safety STOP, then closed DTR and serial.

The timestamp-duplicate counter increased by approximately one per second
(final 599) while timestamp regressions remained zero. This is consistent with
the periodic STATUS stream and GET_STATUS keepalive response occasionally
carrying the same millisecond timestamp; it did not coincide with CRC, parser,
overflow, drop, state, or rate errors.

The stationary endurance subtest passed.

### Disconnect and restart record — 2026-09-25

The remaining R6.1 recovery checks were performed while stationary, under
battery power, without publishing `/cmd_vel`:

- two USB unplug/reconnect cycles both detected the disconnect, kept the node
  alive in a one-second reconnect loop, reopened the same stable by-id device,
  established a new GET_STATUS handshake, sent STOP, and resumed healthy
  telemetry;
- the chassis did not move during either disconnect or reconnect, as confirmed
  by the user;
- an STM32 hardware reset first caused the 300 ms STATUS timeout to inhibit the
  motion gate, then a transport disconnect and session rebuild; MCU uptime reset
  from approximately 921 s to 5.8 s, proving that the reset occurred;
- after STM32 reset, the runtime returned fault-free IDLE with zero requested
  velocity and zero wheel speeds;
- a deliberate ROS driver deactivate/process stop sent STOP and closed DTR; a
  fresh driver process then synchronized normally, sent STOP first, and received
  healthy zero-speed telemetry;
- CRC, parser, overflow, and dropped-frame counters remained zero after every
  recovered session.

R6.1 is accepted for the tested 10-minute duration and two USB reconnect
cycles. The driver was safely deactivated and the serial device released after
the test. R6.2 raised-wheel safety tests remain pending.

## R6.2 raised-wheel safety matrix

Raise all wheels clear of the ground and keep an accessible E-stop/power cut.
Use conservative speeds and perform one case at a time:

- `/cmd_vel` publisher loss and ROS-side timeout;
- driver deactivate and clean process exit;
- forced process termination;
- USB removal during a command;
- STM32 reset during a command;
- E-stop assertion and release;
- software-fault clear using the restricted service;
- reconnect after every preceding case, verifying that motion never resumes
  before a fresh command.

Every case must show a stop and must leave the command gate inhibited until the
documented recovery conditions are met.

### Raised-wheel record — 2026-09-25

The user confirmed that all four wheels were clear of the ground. Conservative
commands were used, and no command publisher was left running after a case.

- Publisher loss passed: one fresh 0.04 m/s command briefly moved all four
  wheels; the 200 ms ROS timeout issued STOP and all reported wheel speeds
  returned to zero.
- Lifecycle deactivate passed: continuous 0.04 m/s wheel motion stopped promptly
  when deactivate issued STOP and closed DTR, with no restart.
- Forced driver termination passed: after `SIGKILL` prevented a ROS-side STOP,
  the STM32 250 ms command timeout stopped the wheels.
- USB removal during motion passed twice: removal stopped the wheels; reconnect
  did not replay a cached command. During the first reconnect exercise, a still
  running publisher supplied genuinely new post-reconnect messages, which is
  distinct from stale-command replay. After that publisher was stopped, reconnect
  remained stationary.
- STM32 reset during motion passed: reset stopped the wheels. A still running
  publisher supplied a fresh command after the new USB session became ready,
  explaining the user-observed brief post-reset movement. With the publisher
  stopped, the rebuilt session remained IDLE at zero speed.
- E-stop assertion/release was skipped at the user's request. It is not recorded
  as passed. The documented PC13 active-low, latched E-stop still requires MCU
  reset and remains an explicit acceptance exception.
- The clear-fault service rejection path passed: a request in fault-free IDLE
  returned `success=False` and sent no clear command.

The initial positive clear-fault attempt exposed an integration defect rather
than proving the service: firmware `CMD_STOP` transitions an
`INVALID_COMMAND` software FAULT to IDLE, while the driver used to send STOP on
fault detection and again before clear. The ROS driver was corrected so a
synchronized, clearable, fully stopped software FAULT inhibits motion and drops
all cached commands without sending STOP; the restricted worker can then send
`CMD_CLEAR_FAULT` directly. All other safety paths retain their STOP behavior.
The corrected build passed all 15 test targets (167 tests, zero failures; 22
cppcheck checks skipped by the ROS environment's cppcheck 2.7 guard).

The repeated hardware positive-path test then passed:

- an out-of-range 201 mm/s frame produced `BAD_VALUE` and a stopped
  `INVALID_COMMAND` FAULT with zero requested and measured wheel speeds;
- the driver synchronized after a same-sequence GET_STATUS handshake retry,
  waited for the first STATUS, preserved the stopped FAULT, and did not send
  STOP;
- `/rosdemo_base_driver/clear_fault` returned `success=True` only after the
  matching clear ACK and a fault-free, fully stopped IDLE STATUS;
- the driver rebuilt the USB session, sent its normal safety STOP, discarded
  every cached command, and remained IDLE with all four wheel speeds zero;
- no `/cmd_vel` was published and no wheel movement occurred during this test.

R6.2 is accepted for every executed case. E-stop remains explicitly untested by
user choice and is carried as a release-acceptance exception rather than being
claimed as passed. The driver was safely deactivated and the serial device
released after the test.

## R6.3 release configuration and final ground check

After R6.1 and R6.2 pass:

- install a stable `/dev/serial/by-id/...` device path or a reviewed udev rule;
- retain the calibrated 0.065 m wheel diameter and 0.395 m effective track;
- retain the 20 Hz command rate and 200 ms ROS timeout below the STM32 250 ms
  timeout;
- choose exactly one owner for `odom -> base_footprint`;
- add supervised startup that configures and activates the lifecycle node only
  after the device path exists;
- run a final low-speed straight, reverse, rotation, and arc check;
- archive logs and the exact release parameter file.

R6 is complete only after the stationary endurance, raised-wheel failure matrix,
and release ground check all pass. R6.0 alone does not authorize those hardware
tests or declare the base control layer complete.

### Release artifacts and deployment

The checked-in release artifacts are:

- `config/base_driver_release.yaml`: the stable STM32 by-id path, 0.065 m wheel
  diameter, 0.395 m effective track, 20 Hz command rate, 200 ms host timeout,
  and `publish_tf: true`;
- `launch/base_driver_release.launch.py`: robot description plus a one-time
  lifecycle configure/activate sequence. A later manual deactivate is not
  automatically undone;
- `systemd/rosdemo-base.service`: waits for the by-id device before launch and
  restarts the launch process after failure.

For the current base-only release, `rosdemo_base_driver` is the sole owner of
`odom -> base_footprint`. `robot_state_publisher` owns the remaining fixed and
wheel transforms. Before a future state estimator is introduced, set
`publish_tf: false` here and transfer ownership deliberately; never run two
owners for the same transform.

Manual release verification, with no `/cmd_vel` publisher running:

```bash
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 launch rosdemo_base base_driver_release.launch.py device:="/dev/serial/by-id/<verified-ID>"
```

The manual stationary verification on 2026-09-25 passed. The lifecycle driver
automatically reached active, synchronized on the stable by-id path, remained
fault-free IDLE at zero wheel speed, published `/joint_states` at 20 Hz, and
published the identity `odom -> base_footprint` transform. `/odom` had exactly
one publisher. Shutdown delivered SIGINT, attempted safety STOP, and both launch
processes exited cleanly.

Install the reviewed service only while the chassis is safely stationary and no
other driver instance is running:

```bash
sudo install -m 0644 \
  /home/jetson/rosdemo_jetson_ws/install/rosdemo_base/share/rosdemo_base/systemd/rosdemo-base.service \
  /etc/systemd/system/rosdemo-base.service
sudo systemctl daemon-reload
sudo systemctl enable --now rosdemo-base.service
systemctl status rosdemo-base.service
journalctl -u rosdemo-base.service -f
```

Stop and remove the service with:

```bash
sudo systemctl disable --now rosdemo-base.service
sudo rm /etc/systemd/system/rosdemo-base.service
sudo systemctl daemon-reload
```

The service is intentionally not installed automatically by the package build.
Installation changes host startup behavior and therefore requires an explicit
operator action.

### Final low-speed ground record — 2026-09-25

The final ground check used the release launch and its exact installed release
parameter file. Each command was published at 20 Hz for approximately two
seconds and followed by an explicit zero Twist. The user confirmed:

- 0.04 m/s forward travelled approximately 8--10 cm in a straight line with no
  visible deviation or wheel anomaly;
- -0.04 m/s reverse returned to the original position with no visible deviation
  or wheel anomaly; the final encoder residual was only `[0, -1, -7, -7]`
  counts;
- +0.38 rad/s produced a smooth counter-clockwise in-place turn of approximately
  40--45 degrees with no center displacement or wheel anomaly;
- -0.38 rad/s produced a smooth clockwise in-place return to approximately the
  original heading with no center displacement or wheel anomaly;
- 0.04 m/s with +0.20 rad/s produced a smooth forward-left arc with all wheels
  behaving normally and no spontaneous stop.

After every case the runtime returned to fault-free IDLE with zero requested and
measured wheel speeds. Host CRC/version/length/rejected-ACK/malformed/unexpected
counters remained zero throughout. The release launch then received SIGINT,
issued the shutdown safety STOP, closed cleanly, and released the device.

R6 functional acceptance is complete for the tested scope. The physical E-stop
test remains the explicit user-approved exception.

The reviewed systemd unit was installed and enabled on 2026-09-25. Its initial
`enable --now` start passed: `ExecStartPre` found the stable by-id device, the
release launch started both processes, the lifecycle driver automatically
reached active, `/odom` had exactly one publisher, and telemetry remained
fault-free IDLE with zero requested and measured wheel speeds. Host parser error
counters remained zero. The user chose to skip an actual host reboot/autostart
observation, so it is recorded as an explicit untested deployment exception and
is not claimed as passed.

Stage R6 is accepted for the executed scope. The ROS base control layer is
functionally complete with two documented user-approved exceptions: physical
E-stop assertion/release and real host reboot/autostart observation. Neither
exception changes the passing results of the implemented protocol, state
publishing, odometry/TF, command safety, calibration, reconnect, process-failure,
fault-clear, release-launch, or systemd initial-start tests.
