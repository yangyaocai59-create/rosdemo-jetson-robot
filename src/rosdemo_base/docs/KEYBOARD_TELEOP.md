# Safe keyboard teleoperation

`rosdemo_safe_keyboard_teleop` is a conservative manual `/cmd_vel` source for
commissioning the base. It does not replace the safety gates in the base
driver.

## Safety behavior

- Default translation speed: 0.04 m/s.
- Default rotation speed: 0.38 rad/s.
- Publish rate: 20 Hz.
- A motion key must continue producing terminal key-repeat events. If no motion
  key arrives for 180 ms, the node publishes zero velocity.
- `k`, Space, or any unsupported key stops immediately.
- Ctrl-C, SIGTERM and terminal EOF attempt three zero commands before exiting.
- The watchdog timer uses steady time, including when ROS simulation time is paused.
- STOP or unsupported input wins over movement keys in the same queued input batch.
- Terminal escape sequences are discarded, including sequences split across reads.
- The base driver still enforces its own command timeout, connection state,
  fault state, lifecycle state, and reconnect interlock.

Run only one `/cmd_vel` source at a time. Use a local terminal for the first
hardware test; terminal or network stalls can make remote keyboard control
awkward even though both watchdogs still stop the chassis.

## Controls

```text
u    i    o        forward-left / forward / forward-right
j    k    l        rotate-left / STOP / rotate-right
m    ,    .        reverse-right / reverse / reverse-left
```

Space and all other keys are STOP.

## Run with the release driver

For this Jetson, start the base in one terminal using the verified device path:

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
ros2 launch rosdemo_base base_driver_release.launch.py device:="/dev/serial/by-id/<verified-ID>"
```

In a second interactive terminal, verify the lifecycle state and start keyboard
control. If a systemd driver is already active, use that driver instead of
starting another one; the serial transport now rejects duplicate driver opens.

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
ros2 lifecycle get /rosdemo_base_driver
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop \
  --ros-args \
  --params-file ~/rosdemo_jetson_ws/src/rosdemo_base/config/keyboard_teleop.yaml
```

For the first live check, raise all four wheels clear of the ground. Start the
node without touching a motion key and confirm that the wheels remain stopped.
Then tap `i`, `,`, `j`, and `l` one at a time. A single tap should create only a
short pulse; holding a key depends on the terminal's keyboard-repeat settings.
Press `k` between directions and use Ctrl-C to finish.

Do not hold a motion key while USB is disconnected or reconnecting. Although
the driver never replays a stored command, newly repeated keyboard events after
reconnection are fresh commands and can legitimately move the base.

## Historical acceptance record (original machine)

Raised-wheel hardware acceptance passed on 2026-09-25 with the release driver
running under systemd. The following behavior was observed and confirmed:

- Starting the keyboard node without a motion key kept all wheels stopped.
- `i` moved all four wheels forward and the 180 ms key watchdog stopped them.
- `,` moved all four wheels in reverse and the watchdog stopped them.
- `j` produced counter-clockwise wheel directions and stopped automatically.
- `l` produced clockwise motion and stopped automatically.
- Ctrl-C exited cleanly after final zero publications; the base remained IDLE,
  all reported wheel velocities were zero, and no chassis or controller fault
  was present.

## Offline check without commanding hardware

Remap the output to an isolated topic:

```bash
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop \
  --ros-args \
  --params-file /home/jetson/rosdemo_jetson_ws/install/rosdemo_base/share/rosdemo_base/config/keyboard_teleop.yaml \
  -r /cmd_vel:=/cmd_vel_keyboard_test
```

The isolated output can be inspected with:

```bash
ros2 topic echo /cmd_vel_keyboard_test
```
