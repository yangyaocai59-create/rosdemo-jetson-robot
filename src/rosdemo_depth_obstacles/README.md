# D455 depth obstacle interface — preparation only

Status: software staging, NOT accepted for driving. On 2026-10-27 the operator
confirmed the fixed bracket and raised the housing center to `(150, 0, 105)` mm
relative to base_link. `rosdemo_description` now owns the nominal mount TF;
a short live camera/model check connected both optical frames successfully.
Physical pointcloud alignment remains unverified and both processing gates
remain off. No navigation configuration or camera startup file was changed.
This package never publishes velocity,
opens hardware, calibrates the IMU or launches a controller.

## Data contract

```
one existing RealSense driver
  /camera/depth/color/points (PointCloud2, camera_depth_optical_frame)
      + TF at the ORIGINAL cloud timestamp
  depth_obstacles
  /perception/depth/obstacles (PointCloud2, base_footprint)
      -> optional LOCAL costmap camera_obstacles layer only
  /perception/depth/diagnostics (DiagnosticArray)
```

YOLO, photographs, 2D lidar SLAM, odometry and global costmap remain separate.
Do not project these depth points into `/scan` or integrate them into the saved
SLAM map. No new Python virtual environment or model download is required.

`config/filter.yaml` defines the interface. `enabled` and `mounting_confirmed`
both default false and must both be true for processing; changes require a
restart. With default settings there is only a diagnostic publisher, no cloud
subscription or output. Installed node/config can be prepared without a camera.

Valid finite points at sensor range 0.30–2.5 m are transformed to
`base_footprint` at acquisition time. Points at height 0.06–0.50 m outside the
provisional chassis footprint are retained and sampled on a 4 cm voxel grid,
up to 5 Hz. These are candidate parameters, not proven detection limits.
Height filtering assumes a level floor; this is not a fitted ground-plane
estimator and must not be used to infer safe stairs/drop-offs or ramp clearance.
Sparse voxel sampling may miss thin objects and needs physical validation.

Missing TF, mismatched frame, stale/zero/future/out-of-order stamps, oversized
clouds and all-invalid depth cause drops and WARN diagnostics. No new empty
cloud is sent to pretend an outage means free space. Valid depth containing
only floor may produce an empty obstacle cloud; that also does not clear
obstacles. Depth NaN/Inf/zero/out-of-range never becomes a free-space ray.

## Files and activation boundaries

* `config/mounting_pending.yaml`: housing-center measurement only, not a TF
  parameter file. Final bracket measurements must be converted to the official
  `camera_link` origin. Driver retains calibrated optical-frame transforms.
* `config/d455_pointcloud_candidate.yaml`: second parameter file for the ONE
  existing camera node; optional pointcloud stream, unchanged RGB/depth settings.
  This ARM64 SDK exposes `pointcloud__neon_.*`, not generic `pointcloud.*`.
  Live static testing confirmed this name; check again after SDK changes.
  `tools/camera/alignment.launch.py` remaps the driver's private
  `/camera/d455/depth/color/points` onto the public input contract above.
  Other launch methods must likewise verify/remap their actual output topic.
* `config/local_costmap_fragment.yaml`: staging fragment, NOT a full Nav2 file.
  Merge into a copy of `local_costmap.local_costmap.ros__parameters`, adding
  `camera_obstacles` before `inflation_layer` in `plugins`. Preserve the existing
  lidar layer, footprint and all motion guards. Layer defaults disabled.
* `launch/prepare.launch.py`: processor only, no driver, TF, costmap or vehicle.

The optional obstacle layer is separate from lidar and uses maximum combination.
The sensor origin is the depth optical frame, even though output coordinates
are `base_footprint`. Marking-only is intentional: clearing is NOT accepted yet.
Otherwise 2D projection of ground/high rays can erase an obstacle that was not
actually observed to disappear. Marking-only can leave ghosts until a layer
reset; do not enable it for autonomous driving in this preparation stage.
Never periodically clear the whole layer just to hide stale obstacles.

### Separate static voxel preview (added 2026-10-27)

`costmap_preview.launch.py` starts two standalone costmaps under
`/depth_preview/camera` and `/depth_preview/fused`, with no controller or base.
This is a separate experiment; the marking-only integration fragment above
and existing navigation launch files are unchanged. Global frame is deliberately
`base_footprint` and is valid for stationary checks only, not for driving.

Processor opt-in `publish_clearing:=true` adds `/perception/depth/clearing`:
finite measured endpoints within separate `clearing_max_range_m` (YAML candidate 6m;
Python fallback 4m)
and ground height
0–1.5m, sampled on 2cm voxels. Actual floor returns may clear intersected 3D
voxels; invalid returns and below-ground ghosts generate no rays. Marking
still uses the filtered 6–50cm obstacle points. No temporal decay, map reset
or invented maximum-range endpoints are used. Unobserved voxels can remain
occupied; removal is not guaranteed simply because a point disappears.

The camera layer uses Humble `VoxelLayer`, 16 vertical cells at 5cm resolution.
The fused preview also includes a separate lidar layer using maximum combination.
Ray origin is the actual depth optical frame. This remains an unaccepted
candidate until the physical mark/remove test passes. Even then the result
does not cover motion, blind zones, glass, freshness stopping or absolute TF
accuracy. The camera's provisional footprint must be rechecked with its bracket.

**Current physical result: marking passed, static removal FAILED.** After the
board was removed, real obstacle points vanished but both preview maps retained
12 lethal cells in the target ROI. Increasing the measured clearing endpoint
range from 2.5m to 4m and then 6m did not remove them. The candidate remains isolated and
must not be merged into driving navigation. No periodic reset/decay or
mark-threshold relaxation was applied to conceal the residuals. See
`docs/COSTMAP_PREVIEW_2026-10-27.md` for evidence and limitations.
Adding a real closer background reduced the old ROI to 3 lethal cells, and
moving it sideways reduced it to 1. Complete removal remains NOT accepted.
The experiment no longer requests repeated manual board repositioning.

The small `depth_costmap_preview` executable uses the NodeOptions constructor
because Humble's standard standalone executable hardcodes the namespace.
`activate_preview.py` checks lifecycle state after any lost transition reply
instead of blindly repeating configuration. Static preview is opt-in:

```bash
# Jetson, same domain/environment as the sensor alignment session:
ros2 launch rosdemo_depth_obstacles prepare.launch.py \
  enabled:=true mounting_confirmed:=true publish_clearing:=true
# Separate Jetson terminal, same environment:
ros2 launch rosdemo_depth_obstacles costmap_preview.launch.py
```

Stop the previous processor first to avoid duplicate obstacle publishers.
PC display file: `tools/camera/d455_costmap.rviz`; domain95,
ROS_LOCALHOST_ONLY=0. Do not start these previews alongside a driving task.

`expected_update_rate: 0.5` is an interval in seconds in Humble. Costmap
freshness/diagnostics alone are NOT a verified emergency-stop interface. Before
driving with camera-required obstacle protection, explicitly integrate its
freshness with the existing supervisor, and test unplug/stale/TF-loss stopping.
Keep the current lidar safety path. Limited camera FOV does not cover the sides
or rear, transparent/dark surfaces and missing depth do not prove clearance.

## Safe preparation command (Jetson only)

No hardware or movement is started by this command; Ctrl+C exits:

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=95 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 launch rosdemo_depth_obstacles prepare.launch.py
```

Expected status: `disabled`. There is deliberately no automatic hook in
`room_mapping.sh`. Do not set both enable flags until the mount has been fixed
and verified. The existing camera preview currently uses isolated domain 95;
future integration needs a single deliberate domain choice, not duplicate
camera drivers in domains 0 and 95.

## After the bracket arrives

1. Remeasure housing position/orientation and complete robot envelope. Convert
   housing origin to `camera_link`, publish that mount from exactly one owner.
2. Enable the optional pointcloud stream on the existing camera; verify frame,
   timestamps and static box/ground alignment with lidar in RViz.
3. Start only the processor, review heights, self-mask, missing depth and thin
   obstacle retention. Adjust limits using actual measurements.
4. Test a standalone costmap preview with no motion output. Verify obstacle
   appearance, then design/validate removal and camera freshness handling.
5. Only after those pass integrate with local navigation and arrange supervised
   movement. No claims of depth obstacle avoidance acceptance before this.

Implementation checked against Humble's upstream ObstacleLayer:
https://github.com/ros-navigation/navigation2/blob/humble/nav2_costmap_2d/plugins/obstacle_layer.cpp

Dense-ray follow-up: clearing now retains measured endpoints without 2 cm
subsampling and accepts valid far-background-only frames. One 14-test suite
passed; live output remained 5 Hz. The same old maps still retained one cell,
so complete clearing is **not accepted**. See the preview report for measured
ray-height coverage and the remaining visibility limitation.

A read-only projective-depth audit is now available in
`tools/camera/audit_projective_clearance.py`. It does not change costmaps.
The current 67-frame static observation found insufficient valid background
coverage for the remaining cell; complete-removal acceptance is still pending.
See `docs/COSTMAP_PREVIEW_2026-10-27.md` for evidence and integration limits.
