# Stage R4: safe cmd_vel control

## Current status and safety boundary

The R4 control path is implemented, tested offline, and accepted on the real
chassis with all four wheels clear of the ground. The lifted-wheel acceptance
was completed on 2026-09-24 using conservative host limits of 0.05 m/s and
0.30 rad/s. Ground-motion calibration remains out of scope until Stage R5.

The STM32 remains responsible for differential kinematics, four wheel-speed PI,
the 250 ms command timeout, E-stop, fault handling, and IWDG. ROS sends only
chassis `linear.x` and `angular.z`; it does not implement motor-level control.

## Command mapping

`geometry_msgs/msg/Twist` maps directly to protocol v1 `CMD_VELOCITY`:

| ROS field | Protocol field | Firmware limit |
|---|---|---:|
| `linear.x`, m/s | signed int32 mm/s | -200..200 |
| `angular.z`, rad/s | signed int32 mrad/s | -1500..1500 |

Values are host-clamped to the configured limits, rounded to protocol units,
and encoded little-endian. Unsupported Twist axes are ignored with a throttled
warning. Any non-finite Twist component is rejected and latches the motion gate
closed for the current USB session.

## Host safety state machine

The lifecycle driver creates the `/cmd_vel` subscription only while ACTIVE.
Each USB session follows this sequence:

```text
disconnected/inactive
  -> GET_STATUS handshake
  -> matching successful ACK
  -> unconditional CMD_STOP
  -> safe IDLE STATUS with zero requested velocity
  -> discard every command received before this point
  -> accept a fresh cmd_vel
```

The motion gate sends a current nonzero command at 50 ms intervals. A zero Twist
sends one explicit `CMD_STOP`. If no fresh command arrives for 200 ms, the gate
sends `CMD_STOP` once and stops refreshing velocity. A later fresh command may
start motion again only if the current session remains healthy.

Motion is inhibited for the remainder of the USB session when any of these
conditions occurs:

- INIT, FAULT, ESTOP, runtime fault, controller fault, diagnostic ownership,
  E-stop flags, or health-manager fault in STATUS;
- required USB/IWDG-ready flags are absent;
- STM32 rejects a command ACK;
- STATUS telemetry is stale for 300 ms;
- a non-finite Twist value is received.

Serial exceptions, USB disconnect, lifecycle deactivate/shutdown, and process
exit invalidate the cached command, attempt `CMD_STOP`, and close DTR. After a
reconnect, commands received while disconnected or during synchronization are
discarded. The driver cannot replay the last velocity from the prior session.

## Parameters

| Parameter | Default | Constraint |
|---|---:|---|
| `command.send_period_ms` | `50` | 10..50 ms; default is 20 Hz |
| `command.timeout_ms` | `200` | greater than send period and less than 250 ms |
| `command.status_timeout_ms` | `300` | 200..1000 ms |
| `command.max_linear_x_m_s` | `0.20` | finite, positive, at most 0.20 |
| `command.max_angular_z_rad_s` | `1.50` | finite, positive, at most 1.50 |
| `transport.read_timeout_ms` | `20` | 1..50 ms and no greater than send period |

For the first lifted-wheel run, override the host limits to conservative values:

```bash
ros2 launch rosdemo_base base_driver.launch.py \
  device:="/dev/serial/by-id/<verified-device>" publish_tf:=true \
  max_linear_x_m_s:=0.05 max_angular_z_rad_s:=0.30
```

## Offline acceptance

Unit tests cover:

- exact protocol bytes and little-endian signed velocity fields;
- rejection of values beyond protocol v1 hard limits;
- configuration invariants that keep the ROS timeout below 250 ms;
- session readiness and rejection before synchronization;
- 20 Hz scheduling using the newest command;
- host clamping and unit conversion;
- zero-command STOP and 200 ms timeout STOP;
- non-finite input inhibition;
- a pending STOP not being cancelled by a newer velocity;
- disconnect/reconnect command invalidation and mandatory fresh command.

An end-to-end pseudoterminal test on 2026-09-24 also exercised the installed
lifecycle node against a simulated protocol-v1 controller. The node emitted no
velocity before the matching handshake and safe-IDLE gate, sent the mandatory
session STOP, then encoded a fresh `(0.04 m/s, 0.10 rad/s)` Twist as
`(40 mm/s, 100 mrad/s)`. With a deliberately coarse 20 ms receive wake-up, send
intervals alternated around the 50 ms deadline without accumulating drift, and
the host STOP arrived approximately 203 ms after the one-shot command. Lifecycle
deactivation produced a final STOP. This test used `/dev/pts/*` with DTR disabled
only for the pseudoterminal; it did not open the real STM32 device.

## Lifted-wheel hardware acceptance plan

Do not run these steps with the chassis on the ground.

1. Secure the chassis so all wheels rotate freely; keep clear of wheels and have
   E-stop/USB disconnect immediately accessible.
2. Launch with conservative limits, configure, and activate without publishing
   `/cmd_vel`. Confirm IDLE, zero requested velocity, and the "motion gate ready"
   log.
3. Publish a short `linear.x=+0.03 m/s` burst. Confirm all four wheel velocity
   signs indicate physical forward, then allow the publisher to stop. Verify the
   ROS 200 ms timeout produces STOP before the MCU 250 ms timeout.
4. Repeat with `linear.x=-0.03 m/s`, then `angular.z=+0.20 rad/s` and
   `angular.z=-0.20 rad/s`. Verify REP-103 signs without changing firmware
   polarity or ROS wheel order.
5. While a low command is being refreshed, test lifecycle deactivate. Confirm an
   immediate stop and DTR close.
6. Reactivate, start a low command, unplug USB, and confirm stop. Reinsert USB
   while publishing nothing; verify reconnect remains IDLE and does not replay.
7. Publish a new post-reconnect command to prove deliberate re-arming, then send
   zero and deactivate.

Record requested velocity, measured wheel signs, stop reasons, timing, ACK
rejections, parser errors, and odometry direction for each case. Do not proceed
to ground motion until every lifted-wheel safety case passes.

## Lifted-wheel hardware acceptance result

Completed on 2026-09-24 with the STM32 powered from the battery and connected
through its native USB CDC interface. No CH340 serial adapter was connected.
The stable `/dev/serial/by-id/usb-STMicroelectronics_...` path was used.

- Activation synchronized through `GET_STATUS`, sent the mandatory STOP, and
  opened the motion gate only after safe IDLE status. Initial requested velocity
  and all four measured wheel velocities were zero.
- A `+0.03 m/s` burst produced positive counts on all four wheels, approximately
  `[+183,+181,+182,+178]`, and the 200 ms host command timeout returned the
  controller to explicit-stop IDLE before the STM32's 250 ms timeout.
- A short `-0.03 m/s` burst did not overcome the left-rear wheel's low-speed
  reverse start threshold. Repeating at `-0.04 m/s` produced consistent negative
  counts `[-321,-312,-321,-312]`. This low-speed start asymmetry is recorded for
  Stage R5 calibration; no ROS or firmware polarity was changed.
- `+0.20 rad/s` produced left/right count changes of approximately
  `[-346,-347]` and `[+303,+342]`. `-0.20 rad/s` produced `[+329,+330]` and
  `[-346,-325]`. Both cases match the expected differential-drive/REP-103 signs.
- Deactivating while `+0.03 m/s` was being refreshed issued STOP and closed DTR.
  Reactivation performed a new handshake and mandatory STOP; the previous
  command was not restored.
- Unplugging USB while `+0.03 m/s` was being refreshed caused the serial session
  to be invalidated and further Twist messages to be ignored. The safety STOP
  write could not reach a physically disconnected device, as expected; the
  operator confirmed that the battery-powered STM32 stopped the wheels using
  its local timeout.
- On USB reinsertion, the driver synchronized, sent STOP, cleared prior commands,
  and stayed IDLE with unchanged counts for more than ten seconds. A fresh
  post-reconnect `+0.03 m/s` burst then moved all four wheels, after which an
  explicit zero Twist stopped them. This confirms deliberate re-arming without
  stale-command replay.
- Throughout the motion cases, STM32 fault state and rejected ACK count remained
  zero. Protocol CRC, version, length, malformed-frame, unexpected-frame, RX
  overflow, and TX-drop counters also remained zero. STATUS, wheel, battery, and
  IMU telemetry remained near 11 Hz, 20 Hz, 2--3 Hz, and 101 Hz respectively.

R4 is therefore accepted for lifted-wheel operation. This result does not
authorize ground driving; wheel calibration and ground testing begin separately
in Stage R5.
