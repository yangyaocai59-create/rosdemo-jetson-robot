# Stage R5: ground calibration

## Scope and safety boundary

R5 calibrates wheel odometry and characterizes loaded ground motion. It does not
change the STM32 motor PI, pin mapping, encoder polarity, protocol fields, or
firmware geometry. It does not introduce SLAM, localization, Nav2, or autonomous
motion.

The first ground run must use the R4 host limits of 0.05 m/s and 0.30 rad/s.
Every command must be bounded in duration, with the operator beside the physical
E-stop. The test area must be level, dry, free of people and obstacles, and large
enough for the commanded stopping distance. Stop immediately on unexpected
direction, wheel stall, oscillation, excessive drift, cable snag, or any fault.

## Parameter ownership

The fixed protocol count scale is 1560 counts per wheel revolution. Do not
calibrate or tune this value.

The ROS parameters below affect host-side joint/odometry conversion:

| Parameter | Initial value | Purpose |
|---|---:|---|
| `geometry.wheel_diameter_m` | 0.065 | count-to-distance scale |
| `geometry.track_width_m` | 0.210 | differential yaw scale |

The launch interface exposes both as `wheel_diameter_m` and `track_width_m`, so
candidate values can be tested without editing the installed YAML.

The STM32 currently uses its own nominal 65 mm diameter and 210 mm track width
when converting `CMD_VELOCITY` to wheel targets. Changing the ROS parameters
does not change physical command response. Any later decision to compensate
commands or update firmware geometry requires a separate review based on R5
measurements.

## Calibration math

For a straight trial using the current ROS diameter:

```text
new_diameter = current_diameter * actual_distance / odom_distance
```

Use signed distances with matching direction, or use absolute magnitudes. Never
combine samples whose signs disagree.

After the diameter is calibrated, calculate effective track width from a turn:

```text
left_distance  = mean(LF, LR wheel travel)
right_distance = mean(RF, RR wheel travel)
new_track      = (right_distance - left_distance) / actual_yaw
```

Equivalently, if the trial odometry used `current_track` and an unwrapped odom
yaw is available:

```text
new_track = current_track * odom_yaw / actual_yaw
```

Use radians and retain signs. Positive yaw is counter-clockwise. A full physical
turn is `+2*pi` or `-2*pi`; do not use only the wrapped quaternion endpoint,
which is near zero after a complete turn. Wheel joint-position differences are
the preferred unwrapped source.

## Test sequence

### R5.0 stationary preflight

1. Put the chassis on the ground with its normal battery and representative
   payload. Route USB so it cannot reach a wheel.
2. Mark a chassis center reference point on the floor and verify the physical
   E-stop while no motion command is active.
3. Launch with `publish_tf:=true`, 0.05 m/s linear limit, 0.30 rad/s angular
   limit, and the current candidate geometry. Configure and activate manually.
4. Confirm IDLE, zero wheel speed, `fault=0`, safe flags, and zero rejected ACK,
   parser, overflow, and drop counters before every trial group.

### R5.1 crawl and low-speed start

1. Send a short 0.04 m/s forward command and explicit zero; confirm forward
   motion and controlled stopping.
2. Repeat in reverse. If any wheel fails to start, stop rather than extending the
   command into the STM32 stall detector.
3. Only after 0.04 m/s passes, characterize 0.03 m/s forward and reverse. Record
   which wheels start, start delay, steady counts/s, and any heading drift.
4. Compare LF/LR and RF/RR count changes. A persistent same-side mismatch is a
   mechanical/control finding, not an odometry polarity adjustment.

### R5.2 straight distance and drift

1. Use a measured straight lane, preferably at least 1 m. Mark the same chassis
   reference point at start and finish.
2. Run at a constant, proven speed with bounded publication, then send explicit
   zero and wait for all wheel speeds to reach zero before measuring.
3. Record start/end joint positions, `/odom`, actual center travel, lateral
   offset, heading error, direction, surface, payload, and battery bus voltage.
4. Perform at least three forward and three reverse trials. Calculate a diameter
   candidate per trial, reject only documented operator/measuring mistakes, and
   use the mean of the retained candidates.
5. Relaunch with the candidate diameter and repeat both directions before
   changing the YAML default.

### R5.3 effective track width

1. Keep the calibrated diameter and mark the chassis center and heading.
2. Perform equal-count clockwise and counter-clockwise turns on the same surface.
   One or more complete physical turns reduces angular marking error.
3. Record start/end wheel joint positions and the signed physical angle. Compute
   effective track width from unwrapped wheel travel.
4. Run at least three trials in each direction. Skid-steer track width is surface
   and load dependent; retain direction-specific results and choose a documented
   compromise only after reviewing their spread.
5. Relaunch with the candidate track width and repeat both directions before
   changing the YAML default.

### R5.4 validation

Validate forward, reverse, clockwise, counter-clockwise, and a gentle arc. Check
distance/yaw scale, straight drift, stopping, four-wheel consistency, low-speed
start, faults, ACKs, protocol errors, and TF continuity. Preserve raw trial data
and the exact candidate parameters.

## Trial record

For every run record:

| Field | Value |
|---|---|
| date/time and trial ID | |
| surface and payload | |
| direction and command | |
| command duration | |
| diameter / track parameters | |
| LF, LR, RF, RR start positions | |
| LF, LR, RF, RR end positions | |
| odom start / end | |
| actual distance or signed yaw | |
| lateral and heading error | |
| motor bus voltage | |
| fault, stop reason, ACK/parser counters | |
| observations | |

Do not begin R6 until candidate geometry has been repeated in both directions,
all safety behavior remains intact, and the accepted values and raw measurements
are recorded.

## Hardware calibration result (2026-09-25)

R5 ground testing was completed on level ceramic tile with battery power and the
native STM32 USB CDC connection. The operator remained beside the E-stop. Every
motion command was duration-bounded and followed by an explicit zero command.
The driver was deactivated and the serial session closed after the final test.

The accepted ROS odometry geometry is:

| Parameter | R3 nominal | R5 accepted |
|---|---:|---:|
| `geometry.wheel_diameter_m` | 0.065 m | 0.065 m |
| `geometry.track_width_m` | 0.210 m | 0.395 m |

These values affect ROS joint/odometry conversion only. The STM32 retains its
firmware-owned command kinematics, encoder scale, motor PI, safety limits, and
fault handling.

### Low-speed and straight-line findings

- All four wheels started in both directions at 0.04 m/s, and the chassis ran
  straight without visible heading drift. This is the preferred loaded-ground
  crawl speed.
- All four wheels also started at 0.03 m/s, but response was less consistent and
  the operator preferred 0.04 m/s. No polarity or wheel-order changes were made.
- Two forward and two reverse distance trials used 0.04 m/s for approximately
  25 seconds. Forward ROS distances were 1.0116 m and 1.0118 m; the measured
  floor distance was approximately 1.01 m with no visible lateral or heading
  error. Reverse ROS distances were 1.0128 m and 1.0130 m, and both returned to
  the start mark.
- The first forward trial implied a 64.90 mm wheel diameter, only 0.16% below
  nominal and below the floor-mark measurement resolution. The 65 mm diameter
  was therefore retained rather than overfitting the measurement.

The planned third forward/reverse repeat was omitted at the operator's request
after the first two pairs produced repeatable results. This limitation is part
of the calibration record.

### Rotation findings

A sustained in-place command at 0.30 rad/s corresponds to only about 0.0315 m/s
per wheel with the firmware command geometry. During the first long CCW attempt,
the STM32 Fault Manager latched a health fault (`runtime_fault=5`,
`stop_reason=6`) after the chassis turned several tens of degrees. The host
immediately inhibited the remaining commands. No visual wheel stop was observed,
but RF startup telemetry was much lower than the other wheels. The chassis was
stationary before `CMD_CLEAR_FAULT` was sent and healthy IDLE was verified.

At 0.38 rad/s, equivalent to approximately 0.04 m/s per wheel, a three-second
CCW test completed without fault. Four longer, equal-duration trials then used
480 commands at 20 Hz (approximately 24 seconds):

| Trial | ROS track used | Wheel yaw numerator | ROS unwrapped yaw | Measured yaw | Implied track |
|---|---:|---:|---:|---:|---:|
| CCW-1 | 0.210 m | +2.019848 m | +551.1 deg | about +285 deg | 0.406066 m |
| CW-1 | 0.210 m | -1.958259 m | about -534.3 deg | about -280 deg | 0.400714 m |
| CCW-2 | 0.403 m | +2.014546 m | +286.4 deg | about +300 deg | 0.384750 m |
| CW-2 | 0.403 m | -1.959307 m | -278.6 deg | about -290 deg | 0.387103 m |

All four long trials remained centered to visual inspection. The ROS center
shift was at most about 5 mm per trial. Both CW trials approximately undid their
preceding CCW trial. No protocol, overflow, TX-drop, ACK, runtime, or controller
fault occurred during the 0.38 rad/s trials.

The four implied track widths span 0.384750..0.406066 m and average 0.394658 m.
The accepted 0.395 m compromise maps the recorded trials to yaw errors between
approximately -2.6% and +2.8%. This spread is expected for four-wheel skid-steer
motion and is specific to the tested surface, tire condition, load, and speed.

### Final combined-motion validation

With the 0.395 m candidate active, a three-second command of 0.05 m/s forward
and +0.10 rad/s produced a smooth left arc. All four wheels ran continuously,
the right wheel travel exceeded the left wheel travel, and the operator observed
no abnormal motion or spontaneous stop. ROS reported approximately 0.165 m
forward travel, 0.008 m left displacement, and +7.0 degrees yaw. The final
status was healthy IDLE with zero requested velocity and zero communication
errors; motor-bus voltage during R5 remained approximately 10.98..11.02 V.

R5 is accepted for the tested ceramic-tile configuration. R6 stability and
release acceptance remains a separate stage and must not start automatically.
