# rosDemo ROS 2 base driver design

## Scope and safety boundary

Current scope is limited to the chassis ROS 2 driver, odometry, base TF, safe
control, and stability acceptance. SLAM, Nav2, lidar, and autonomous navigation
are explicitly out of scope.

Stage R0 implements only the protocol library and offline tests. It has no serial
transport, ROS node, device access, DTR handling, or command scheduler, so it cannot
move the chassis. The STM32 remains responsible for differential kinematics,
four wheel-speed PI loops, the 250 ms command timeout, E-stop, Fault Manager, and
IWDG. The host must not duplicate the motor-level PI loops or undo the MCU's wheel
polarity normalization.

This document records the original staged design. R0 through R3 are now accepted,
and the R4 implementation is offline-tested; see `R4_SAFE_CONTROL.md` for the
current motion interface and mandatory hardware gate.

Protocol authority for this stage:

- `rosDemo/docs/ROS2_UBUNTU_HANDOFF.md`
- `rosDemo/docs/usb_cdc_protocol_v1.md`
- `rosDemo/Tools/usb_cdc_test.py`
- `rosDemo/Tools/wheel_odometry_test.py`

## Package structure

Current R0 files:

```text
ros2_ws/src/rosdemo_base/
├── CMakeLists.txt
├── package.xml
├── README.md
├── docs/R0_DESIGN.md
├── include/rosdemo_base/protocol_v1.hpp
├── src/protocol_v1.cpp
└── test/test_protocol_v1.cpp
```

Planned additions are staged, not present in R0:

```text
include/rosdemo_base/serial_transport.hpp   # R1
include/rosdemo_base/mcu_time.hpp           # R2/R3
include/rosdemo_base/odometry.hpp           # R3
src/serial_transport.cpp                    # R1
src/base_driver_node.cpp                    # R1 lifecycle shell; publishers in R2+
src/odometry.cpp                            # R3
config/base_driver.yaml                     # added with the node
launch/base_driver.launch.py                # added only after safe lifecycle behavior
test/test_serial_transport.cpp              # pseudoterminal tests, no real chassis
test/test_odometry.cpp                      # R3 offline geometry tests
```

## Node structure planned for R1-R4

One `rclcpp_lifecycle::LifecycleNode` named `rosdemo_base_driver` will own three
separate components:

```text
SerialTransport -> protocol_v1::StreamParser -> typed telemetry dispatch
                                                  |
                                                  +-> ROS publishers (R2/R3)
cmd_vel safety gate -> command scheduler -> SerialTransport (R4 only)
```

- `on_configure`: validate parameters and allocate transport/protocol objects;
  never enable motion.
- R1 connection: open the configured CDC path, assert DTR, clear host input and
  parser state, choose a fresh sequence, send only `CMD_GET_STATUS`, and wait for
  its matching ACK before accepting telemetry.
- `on_activate`: activate publishers and create the R4 subscription, but inhibit
  motion until the current USB session is synchronized, stopped, and safe; then
  require a new post-synchronization `/cmd_vel` sample.
- disconnect/reconnect: invalidate the cached velocity immediately, reset parser
  and MCU time mapping, and never restore or replay an old command.
- deactivate, shutdown, serial error, and `/cmd_vel` timeout: in R4, best-effort
  `CMD_STOP` followed by DTR close/transport shutdown as applicable.
- FAULT or ESTOP: publish ERROR diagnostics and block nonzero velocity. Fault
  clearing remains an explicit operator policy, never an automatic retry loop.

The R1 whitelist is read-only telemetry: `STATUS`, `WHEEL_STATE`,
`BATTERY_STATE`, and `IMU_STATE`. R1 sends only the non-motion
`CMD_GET_STATUS` session keepalive.

## Planned parameter table

These parameters are the interface proposal for the later node; none is declared
or consumed by R0.

| Parameter | Type | Proposed default | Stage | Meaning/constraint |
|---|---|---:|---|---|
| `transport.device` | string | no implicit device | R1 | Prefer `/dev/serial/by-id/...`; never guess an ACM number |
| `transport.baud_rate` | int | `115200` | R1 | CDC line setting for consistency; not the USB bus rate |
| `transport.read_timeout_ms` | int | `20` | R1 | Bounded read wait |
| `transport.reconnect_period_ms` | int | `1000` | R1 | Delay between reconnect attempts |
| `transport.assert_dtr` | bool | `true` | R1 | Required host-session behavior when supported |
| `protocol.keepalive_period_ms` | int | `800` | R1 | `CMD_GET_STATUS`, safely below the 1.2 s session expiry |
| `protocol.reply_timeout_ms` | int | `500` | R1 | Matching ACK/initial STATUS deadline |
| `protocol.max_payload_bytes` | int | fixed `52` | R0 | Not user-adjustable; protocol v1 invariant |
| `frames.battery` | string | `base_link` | R2 | Motor-bus measurement frame |
| `frames.base_footprint` | string | `base_footprint` | R3 | Planar base frame |
| `frames.odom` | string | `odom` | R3 | Wheel-odometry parent frame |
| `frames.imu` | string | `imu_link` | R2 | Raw IMU frame |
| `wheels.joint_names` | string array | four documented names | R2 | Must exactly match the URDF, ordered LF/LR/RF/RR |
| `wheels.counts_per_revolution` | double | `1560.0` | R2/R3 | Current verified encoder/gearing value |
| `geometry.wheel_diameter_m` | double | `0.065` | R3/R5 | Initial value; calibrate in R5 |
| `geometry.track_width_m` | double | `0.210` | R3/R5 | Initial effective track; calibrate in R5 |
| `publish_tf` | bool | `false` | R3 | Avoid duplicate `odom -> base_footprint` publishers |
| `command.timeout_ms` | int | `200` | R4 | Host timeout, shorter than the MCU's 250 ms timeout |
| `command.send_period_ms` | int | `50` | R4 | 20 Hz command heartbeat |
| `command.status_timeout_ms` | int | `300` | R4 | Inhibit motion when STATUS becomes stale |
| `command.max_linear_x_m_s` | double | `0.20` | R4 | Must not exceed the MCU boundary |
| `command.max_angular_z_rad_s` | double | `1.50` | R4 | Must not exceed the MCU boundary |

The motor-bus measurement must be labeled as such; it is downstream of the
DC-DC converter and must not be presented as trustworthy battery state-of-charge.

## Protocol v1 implementation

The R0 library provides:

- CRC16-CCITT-FALSE (`poly=0x1021`, `init=0xFFFF`, no reflection or final XOR);
- frame encoding with little-endian sequence, payload length, and CRC;
- maximum payload enforcement at 52 bytes;
- incremental stream parsing across arbitrary chunks;
- multiple frames per input chunk;
- noise removal while retaining a trailing partial SOF byte;
- byte-wise recovery after invalid version, invalid length, or CRC;
- fixed-size typed decoding for ACK, STATUS, WHEEL_STATE, BATTERY_STATE, and
  IMU_STATE, including signed two's-complement little-endian values;
- parser counters for valid frames, CRC/version/length errors, and discarded bytes.

Unknown message types are preserved as valid generic frames when framing and CRC
are valid. This keeps the parser forward-compatible without assigning them v1
semantics.

## Test plan

### R0 acceptance (offline, automated)

| Area | Test | Pass condition |
|---|---|---|
| CRC | canonical ASCII `123456789` vector | result `0x29B1` |
| Encoding | `CMD_GET_STATUS` and signed velocity reference vectors | byte-for-byte match with Python reference |
| Bounds | payload lengths 52 and 53 | 52 accepted; 53 rejected |
| Split input | split one frame at every byte boundary | exactly one identical frame each time |
| Sticky input | two concatenated frames | both returned in order |
| Noise | arbitrary bytes and SOF split across calls | noise dropped and frame recovered |
| Re-sync | bad version, length, and CRC before a valid frame | error counted; following valid frame recovered |
| Deep re-sync | valid frame begins inside a corrupt candidate | embedded valid frame recovered |
| Endianness | every telemetry payload, signed extrema included | all documented offsets decode exactly |
| Reset | parser reset | buffered bytes and counters cleared |
| Build | `colcon build` | no compile/link failure |
| Test | `colcon test` + result summary | zero failed tests |

No `/dev/ttyACM*` or `/dev/serial/*` path may be opened during R0 tests.

### Later-stage gates

- R1: read-only pseudoterminal tests, then hardware STATUS/WHEEL/BATTERY/IMU
  frequency and timestamp checks; repeated unplug/reconnect; prove no velocity
  frame is ever emitted.
- R2: ROS topic types, units, QoS, frame IDs, diagnostics counters, unavailable
  IMU orientation, and motor-bus labeling.
- R3: count origin, `uint32` timestamp wrap/reset, straight/left/right odometry,
  TF ownership, and no discontinuity on node/MCU restart.
- R4: only after R1-R3 pass; first inspect TX on a pseudoterminal, then raised-wheel
  tests. Verify 20 Hz, 200 ms host timeout, STOP on deactivate/shutdown/error,
  FAULT/ESTOP inhibit, and no stale command after reconnect.
- R5: ground calibration of effective diameter/track, direction, low-speed start,
  and four-wheel consistency.
- R6: long-duration run, USB removal, process crash, Jetson reboot, MCU reset,
  E-stop, stall, logs/diagnostics, udev rule, launch, and Release acceptance.

Each stage stops for review before advancing. Nav2 and autonomy begin only as a
separate project after R6 acceptance.
