# Stage R1: USB CDC read-only communication

## Implemented boundary

R1 adds a POSIX serial transport, a read-only protocol session, and a ROS 2
LifecycleNode. It does not subscribe to `/cmd_vel`, publish the R2 state topics,
or contain a code path that constructs `CMD_VELOCITY`.

Allowed host messages are:

- `CMD_GET_STATUS` during normal operation, every 800 ms by default;
- `CMD_STOP` as a safety-only action during deactivate, shutdown, connected error
  cleanup, or if an incoming STATUS unexpectedly reports ACTIVE/nonzero request.

On every connection or reconnection the node:

1. opens the explicitly configured device and asserts DTR;
2. configures raw 115200 8-N-1 and flushes stale input;
3. resets the parser, counters, telemetry cache, and timestamp history;
4. chooses a fresh sequence and sends `CMD_GET_STATUS`;
5. requires a successful matching ACK before declaring synchronization;
6. retries from a clean session after timeout, read/write failure, HUP, or unplug.

Closing the session attempts `CMD_STOP`, deasserts DTR, and closes the descriptor.
No state capable of representing a previous velocity command exists in R1.

## Parameters

| Parameter | Default | Constraint |
|---|---:|---|
| `transport.device` | empty | Required; use `/dev/serial/by-id/...` when available |
| `transport.baud_rate` | `115200` | Fixed by this implementation |
| `transport.read_timeout_ms` | `20` | 1..1000 |
| `transport.write_timeout_ms` | `200` | 1..5000 |
| `transport.reconnect_period_ms` | `1000` | 50..60000 |
| `transport.assert_dtr` | `true` | Keep true for STM32; false is only for PTY tests |
| `protocol.keepalive_period_ms` | `800` | 100..1000; below the MCU's 1.2 s session timeout |
| `protocol.reply_timeout_ms` | `500` | 50..5000 |
| `protocol.report_period_ms` | `1000` | 200..60000 |

## Start procedure

Keep the chassis clear and verify the E-stop before opening the real CDC device.
First identify the device without guessing its ACM number:

```bash
lsusb -d 0483:5740
ls -l /dev/serial/by-id/
udevadm info --query=property --name=/dev/ttyACM0
```

Set `transport.device` in `config/base_driver.yaml`, then run the lifecycle node:

```bash
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 run rosdemo_base rosdemo_base_driver \
  --ros-args --params-file \
  /home/jetson/rosdemo_jetson_ws/src/rosdemo_base/config/base_driver.yaml
```

In another terminal:

```bash
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
ros2 lifecycle set /rosdemo_base_driver configure
ros2 lifecycle set /rosdemo_base_driver activate
```

Stop safely with:

```bash
ros2 lifecycle set /rosdemo_base_driver deactivate
```

## Hardware acceptance checklist

- USB identity is STM32 `0483:5740` and the configured path resolves to it.
- Matching GET_STATUS ACK is received after each connection.
- Measured rates are approximately STATUS 10 Hz, WHEEL 20 Hz, BATTERY 2 Hz,
  and IMU 100 Hz.
- Parser CRC/version/length errors remain zero.
- Firmware `RX overflow` and `TX drop` counters do not increase.
- MCU timestamps advance without regression; normal `uint32` wrap is accepted.
- Runtime remains IDLE, requested vx/wz stay zero, and the chassis never moves.
- IMU reaches READY/valid and its sample counter advances.
- Unplug causes immediate session loss; replug creates a new matching-ACK session.
- Reconnect does not reuse telemetry cache or any old sequence expectation.
- Deactivate emits safety STOP, drops DTR, and closes the device.

Do not proceed to R2 until this checklist has passed on the real STM32 device.

## Hardware acceptance result (2026-09-24)

R1 passed against the STM32 USB CDC device at
`/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00`.
The test used the user's `dialout` membership through `sg dialout`; a new login
session is required before ordinary processes inherit that group membership.

- The node synchronized through a matching GET_STATUS ACK on initial connection
  and again after a physical unplug/replug.
- Observed rates were STATUS 11--12 Hz, WHEEL 19.9--21 Hz, BATTERY 2--3 Hz, and
  IMU 100--102 Hz. GET_STATUS can cause an additional immediate STATUS, BATTERY,
  and IMU reply, which accounts for rates slightly above the periodic rates.
- Host parser CRC/version/length errors, malformed payloads, unexpected messages,
  and timestamp regressions remained zero.
- Firmware CRC errors, RX overflows, and TX drops remained zero.
- The controller stayed IDLE with fault code zero, requested velocity zero, and
  wheel speed zero before and after reconnect. R1 contains no velocity-command
  path, so no old motion command can be restored.
- Physical removal was detected as a read/write disconnect. Reconnection created
  a clean session and telemetry returned at the expected rates.
- An initial test with the STM32 powered by USB confirmed recovery across a full
  controller power cycle. A follow-up test with battery power held on confirmed
  USB-only disconnect and reconnect: the last pre-disconnect STATUS timestamp was
  about 170.9 s and the first post-reconnect timestamp was about 222.3 s, proving
  MCU uptime remained continuous. The driver detected removal, retried through the
  stable by-id path, established a clean matching-ACK session, and recovered all
  telemetry without resetting the controller.
- IMU state was READY with flags `0x05` (valid and initialized), but the gyro-bias
  valid flag was not set. This does not block R1 transport acceptance; R2 must
  expose it as a diagnostic condition, and IMU-dependent use requires calibration.
- Repeated equal timestamps were observed only when GET_STATUS returned the most
  recent sample in addition to periodic telemetry. They were not regressions and
  are permitted by the protocol.

The R1 node was deactivated and stopped after the test. R2 was not started.
