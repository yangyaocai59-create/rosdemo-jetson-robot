> 当前固定命令和异常处理请看 [SEARCH_QUICKSTART.md](SEARCH_QUICKSTART.md)。以下包含历史记录。

# Object recognition workflow — 2026-10-27

> Latest rule: doorway REGION, radius 0.60 m about the original map start.
> Each task must depart inside this region and returns to its own actual
> departure pose and heading. Earlier fixed-point restrictions below are
> historical and superseded. No past target or search progress is loaded.

> **Current fixed-home rule (2026-10-28):** the original doorway is the fixed
> search departure and return pose. `fixed_search_home.json` binds this pose to
> the saved map path and hash. Older descriptions below of returning to the
> current launch pose are historical and superseded. Each task still starts
> with empty target and search history. No automatic relocation is performed.

> Current policy (2026-10-28): every search starts fresh. Historical candidate
> revisits and remaining-route workflows below are experiment records only,
> not supported task inputs. The runtime accepts an environment checkpoint and
> generates its own route from live robot TF while paused. It never loads old
> target coordinates, photos, visited stations, or prior search plans.

User decision: discontinue camera point-cloud obstacle avoidance. Keep camera
RGB + aligned depth for supported object recognition, optical-axis distance and photos.
Lidar mapping/navigation remains separate. No camera-derived obstacle layer is
connected to production navigation. Experimental depth-obstacle files and
failure evidence are retained, not accepted for navigation.

Jetson terminal, separate terminals:

```bash
bash ~/rosdemo_jetson_ws/tools/camera/start_d455_preview.sh
bash ~/rosdemo_jetson_ws/tools/camera/start_detection.sh all
```

PC browser: http://192.168.43.3:8082 . No RViz required for recognition.

After a target is detected with valid depth, Jetson terminal:

```bash
bash ~/rosdemo_jetson_ws/tools/camera/capture_object.sh --target bottle
```

Photos and metadata go to ~/rosdemo_photos/. Detection does not issue velocity
commands. The capture records a map-frame estimated surface point only when valid depth,
matching CameraInfo, and map-to-camera and map-to-base TF are available at
the image timestamp. Otherwise metadata gives an explicit unavailable reason.
The estimate is not the object center or a navigation goal; depth, mounting
extrinsics, and localization accuracy limit it. Distance is optical Z, not
ground travel distance. Autonomous approach is not implemented. Object classification and depth accuracy still need on-scene confirmation.

start_detection.sh defaults to all; apple/bottle are optional filters.
Labels are extracted from the installed ONNX metadata (80 categories).
Capture accepts any of these labels, or --target any (the default) to select
the highest-confidence detection with valid synchronized depth.
Recognition alone does not guarantee the predicted category is correct.
Both pointcloud.enable and ARM64 pointcloud__neon_.enable are false in the
normal camera configuration. The historical alignment launcher explicitly
loads a pointcloud candidate and should not be used for this workflow.


## Map-position capture (requires existing localization)

The camera driver, detector, capture process, robot model and localization
must share one ROS domain. For the existing domain-0 localization system,
start the camera and detector in domain 0 using these commands in separate
Jetson terminals, after stopping any existing camera preview/detector:

```bash
ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 bash ~/rosdemo_jetson_ws/tools/camera/start_d455_preview.sh
ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 bash ~/rosdemo_jetson_ws/tools/camera/start_detection.sh all
ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 bash ~/rosdemo_jetson_ws/tools/camera/capture_object.sh --target bottle
```

No additional chassis driver is started by these camera commands. Confirm that
the existing localization, robot_state_publisher, driver optical TF and camera
mount form a valid map-to-camera chain before relying on the estimate. A stationary live capture on 2026-10-27 produced an estimated map point;
independent distance/coordinate accuracy has not yet been measured. `--allow-missing-depth`
can save a photo without an estimated map point, with the reason in metadata.
A current TF alone does not establish localization quality; inspect map/scan
alignment before use.


## Stationary test 2026-10-27

The user confirmed saved-map alignment in PC RViz. A bottle was detected,
the aligned depth was 0.724 m (optical Z) and its estimated map surface point
was approximately (1.056, -0.021, 0.389) m. Result and TF times were saved
with the image under `~/rosdemo_photos/bottle_20261027T115552Z_1793102152144284912/`.
This validates data flow and same-time TF lookup, not positioning accuracy or
operation while moving. An initial capture had an unavailable TF; the capture
now warms the TF listener before choosing a recent frame and retains explicit
unavailable status if the exact-time transform is missing.


## One-command object vision

Jetson terminal, only when no camera or detector is already running:

```bash
bash ~/rosdemo_jetson_ws/tools/camera/start_object_vision.sh
```

It defaults to domain 0 and all supported classes, starts only the camera and
detector, and stops them on Ctrl+C. It does not start localization or the
chassis. If another camera process already owns the device, close that session
first; do not start two. PC browser: http://192.168.43.3:8082.

With independently confirmed localization and static TF active in domain 0,
Jetson terminal:

```bash
ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 bash ~/rosdemo_jetson_ws/tools/camera/capture_object.sh --target bottle
```

Use `--target any` for the highest-confidence depth-valid supported class.
The surface estimate does not establish accessibility or object identity;
no autonomous goal is issued.

## Static observation

A 10 s read-only observation captured 30 bottle detections with valid same-time
map TF; axis ranges were x=1.55 cm, y=0.57 cm, z=0.16 cm. This is repeatability
in the observed scene only, not absolute position accuracy. No multi-object
tracking is performed, so the values assume the same bottle remained fixed.
Evidence: `logs/acceptance/objects_20261027/position_stability.json`.


## Two-view stationary comparison

On 2026-10-27 the user confirmed the same bottle stayed fixed, the short
manual forward and stop were normal, remote control exited, and RViz alignment
remained normal. Estimated robot map displacement was 24.5 cm; estimated
object XY points differed by 1.93 cm. This is an observed consistency, not
absolute accuracy. The second detection was within 2 pixels of the image top
and may be cropped, which can move the estimated surface point. Capture now
reports `target_near_image_edge` for this case. Evidence:
`logs/acceptance/objects_20261027/multiview_result.json`. No autonomous
navigation was involved.


## Object mission preparation

`preview_object_mission.py` uses one saved capture and a saved trinary map to
find possible 0.8 m stand-off viewing poses. It treats unknown cells and map
edges as occupied, requires at least 0.45 m static clearance plus cell margin,
checks a 2-D map visibility ray and an A* route without corner cutting. It does
not contact ROS or navigate. For review only:

```bash
python3 ~/rosdemo_jetson_ws/tools/camera/preview_object_mission.py \
  --capture ~/rosdemo_photos/bottle_20261027T121029Z_1793103028477819336/metadata.json \
  --map ~/rosdemo_room_sessions/room_20261026_174551/map_003.yaml \
  --output ~/rosdemo_jetson_ws/logs/acceptance/objects_20261027/mission_preview.json
```

On this historical capture the preview produced static candidates; no live
Nav2 planning, dynamic obstacle check, target re-identification, return-path
check, navigation or photograph at a new goal was performed. The photo was
near the image edge; poses are examples, not authorized live targets. Actual
execution requires fresh perception and localization, lidar and control health,
validated Nav2 paths in both directions, a plan for re-identifying the object,
and safe cancellation, stop and return behavior.

## Moved-object search preparation (2026-10-27)

The user moved the bottle elsewhere in the saved map. A fresh stationary
snapshot no longer contained a bottle; its previously captured coordinate is
not used by the search planner. `prepare_object_search.py` creates static
search stations inside the saved rectangle, from the current robot pose,
using known-free cells with 0.45 m clearance plus discretization margin.
The current preview has 22 stations and about 35.72 m of transit before return.
Four proposed headings per station are only a sampling strategy, not proof of
camera coverage or guaranteed recognition. Tables in this scene are currently
misclassified as airplanes and must not satisfy the bottle target.

`check_search_paths.py` sends only ComputePathToPose, verifies stationary wheel
feedback and absent chassis command publishers, and checks the first station
and return using live Nav2. The first outbound route was 1.186 m, return
1.203 m. No NavigateToPose or velocity commands were issued. Evidence:
`logs/acceptance/objects_20261027/search_{start,preview,live_paths}.json`.

One offline check verified static path clearance, rectangle bounds, rejection
of an out-of-map start, and successful results for both live planner queries.
Full search execution is still pending: a bounded mission controller must
integrate the existing independent safety supervisor, fresh repeated bottle
confirmation, cancellation and verified stop, same-time target capture,
re-observation/approach, and return. The scripts above are previews and must
not be presented as a runnable autonomous search mission. Saved localization
still uses its isolated command topic; do not bridge it to bypass that mode.

## Bounded search trial controller

`run_object_search.py` now visits a finite number of prepared stations using
NavigateToPose under the existing independent `exploration_session` heartbeat,
health, map/odom/scan freshness and bounds supervisor. It creates no velocity
publisher. It requires the real, single chassis command subscriber and the
supervisor's explicit paused startup state. Do not run it against the isolated
saved-localization launch or bridge that launch's disabled command topic.

At each arrived heading it verifies four stopped wheels and observes continuously for up to four
seconds. Confirmation requires three distinct frames within two seconds, with
the newest at most one second old, exactly one bottle,
confidence >=0.6, valid depth 0.4–2.5 m, non-cropped box and stable box/depth.
It then captures fresh RGB-D and image-time map TF, checks the capture, and
returns to its recorded launch pose. It does not identify an individual bottle
among identical bottles and does not guarantee exhaustive room coverage.
This first implementation photographs at the observation pose; additional
close approach is deliberately not part of the trial.

The trial defaults to at most three stations and 300 seconds including return,
reserving time before starting another leg. Camera loss or supervisor/navigation
failure cancels the task and leaves it stopped; it does not attempt blind return.
SIGINT/SIGTERM requests cancellation through the supervisor, including when an
action-acceptance response is late. A result JSON records return and verified
wheel-stop separately. Motion needs `--allow-motion`; setup remains an engineer
managed launch until the first real trial is reviewed.

The single offline suite for this change passed 20 checks, including stale and
future images, duplicate frames, wrong class, ambiguous bottles, invalid depth,
cropped detections, depth/box jumps, coordinate conversion and static path tests.
Evidence: `logs/acceptance/objects_20261027/search_offline.log`.

First real search trial completed 3 stations / 12 headings, returned and verified four-wheel stop. The user confirmed normal motion/return, no collision and aligned RViz. No bottle was confirmed; no new target photo was taken. Remaining search is incomplete. Evidence: `logs/acceptance/objects_20261027/search_trial_01/result.json`.

## 2026-10-28 visual cadence and candidate centering

Trial 03 returned and verified stop, but did not confirm or photograph the
bottle: the revisit had 14 detection messages in about four seconds and bottle
confidence only 0.38–0.45, below the 0.60 confirmation threshold. This is not
proof of a camera freeze. Camera input remains 640x480 at 15 FPS; reducing
resolution would shrink the approximately 23-pixel-wide target further.

Detector scheduling now requests up to 10 Hz, while annotated image publishing
is capped at 3 Hz and target logging at one message per two seconds. Actual
stationary vision-only measurement: 96 samples, 4.97 Hz, median image age 91 ms,
p95 263 ms, maximum delivery gap 509 ms, median inference 27.7 ms. Navigation
was not running, so this does not establish full-stack performance.
Evidence: `logs/acceptance/objects_20261028/vision_cadence.json`.

Repeated 0.35-confidence bottle candidates can now trigger bounded centering;
this does not relax the 0.60 final confirmation requirement. Candidate depth,
same-time base/camera TF and CameraInfo must be valid. A turn is limited to
15 degrees, at most two attempts, and uses existing Nav2 and safety supervision.
After each turn it verifies stopped wheels and re-observes. It does not approach
on weak recognition or search indefinitely. `nav2_object_search.yaml` keeps the
existing speed and obstacle settings, with yaw goal tolerance 0.04 rad for small
centering turns; the runner checks the loaded parameter before enabling.
The original navigation configuration remains unchanged. Use the dedicated
file via `nav_params_file` when engineering launches the search stack.

One offline suite passed 23 checks. Actual centering motion has NOT yet been
validated. Only camera/detector were started today; no chassis/navigation launch.

## Fresh-search-only task entry — 2026-10-28

The executable no longer accepts a prepared route as input. Required
`--checkpoint` accepts a rectangle environment-map checkpoint; the loader
whitelists only map prefix, rectangle and the map's original boundary anchor.
The original anchor defines the environment boundary, NOT a target or the new
return pose. Saved last_pose, target positions, photos, visited_viewpoints,
visited headings and previous-trial references are discarded without loading
referenced files. Legacy search/revisit JSON is rejected as a checkpoint.

After stationary/health checks, the runner obtains live map-to-base TF and
computes a fresh route while paused. Its return pose is this current robot pose.
It then clears all detection samples and requires new image timestamps before
enabling. Each process starts with empty visited history and no target/photo.
The default station cap is 22, with the existing finite duration and return
reserve; reaching a time limit does NOT mean complete map coverage. Repeating
a task starts the search anew; it does not resume the previous incomplete one.
Same input map and same current pose may naturally produce the same route.

Records remain in session directories for diagnosis only. The task writes
`fresh_plan.json`, photos and result evidence but does not read a previous
session's result or candidate. No evidence files have been deleted.

CLI shape (requires a correctly configured, paused independent supervisor and
live localization; this is NOT a standalone launch command):

```
python3 tools/camera/run_object_search.py NEW_OUTPUT_DIRECTORY \
  --checkpoint /home/jetson/rosdemo_checkpoints/latest_room_mapping.json \
  --allow-motion --max-seconds 300
```

The current supervisor requires origin-aligned rectangle bounds. Rotated or
translated boundary anchors are rejected explicitly, not approximated.
One offline suite passed 27 tests, including contaminated-history route
invariance, use of current rather than stored pose, legacy plan rejection and
invalid bounds. Help/import checking exposed a Humble compatibility issue with
AsyncParameterClient; the runner now uses the standard GetParameters service.
The corrected help entry loads successfully under the installed ROS environment.
No real movement was performed for this change. Evidence:
`logs/acceptance/objects_20261028/fresh_search_offline.log`.

## Found bottle, capture TF failure — 2026-10-28

User-run `~/rosdemo_photos/search_20261028_120022` searched from fresh live
pose and confirmed a bottle near 1.11 m with about 0.80 confidence. RGB/depth
photo was saved at `~/rosdemo_photos/bottle_20261028T040520Z_1793160319306640381`.
Exact-time map TF was unavailable (latest transform about 0.616 s older than
the image at the reported lookup); the runner rejected the mapped-photo result,
paused and verified four stopped wheels. It did NOT return or complete the task.

Capture now has `--require-map-position`. The search caller uses it to select
only fresh RGB-D/detection samples for which both map-camera and map-base TF
are available at that exact image time. It never substitutes latest TF. If no
such sample arrives by the finite timeout it saves no mapped success. Ordinary
photo-only capture retains its explicit unavailable-position behavior.
The subsequent stationary check did not obtain a matched frame; later process
inspection found all localization/navigation nodes exited while vision remained.
Live verification of this fix is still pending restored stationary localization.
No motion or restart was issued during this diagnosis.

Static verification after restoring localization succeeded. The user confirmed
map/scan alignment and correct robot pose. `--require-map-position` saved
`~/rosdemo_photos/bottle_20261028T041254Z_1793160774345985107` with exact-image-time
map TF, confidence 0.7715, depth 1.112 m, snapshot age 0.1003 s and estimated
surface position (4.19964, -5.35501, 0.10825) m. These coordinates belong only to
this diagnostic observation and are not future search input. The stationary
base log reported all wheel cps zero; navigation was not started. This validates
one stationary capture after the fix, not an end-to-end search/return regression.
Evidence: `logs/acceptance/objects_20261028/tf_capture_restored.json` and
`tf_fix_localization.log`. Previous failed mission result remains unchanged.

## Fixed doorway departure and return

`tools/camera/fixed_search_home.json` stores the original mapping start pose,
approximately map (0, 0, 0 rad), as explicitly requested by the user. It is
separate from target memory, current parking pose and the map boundary anchor.
The file is never automatically rewritten on a task start or finish. A changed
map path or image hash is rejected and requires explicit home configuration.

`run_object_search.py` now checks live localization against this home before
planning and again before enabling motion: within 0.15 m and 0.20 rad. Failure
refuses search with an explanatory message; it does not send a navigation goal
to relocate the robot or replace its localization pose. Return always targets
the stored doorway and verifies the same tolerances plus stopped wheels. Reports
record fixed home and actual starting pose separately. Fresh route computation
uses the actual verified departure pose, never an old bottle coordinate.

The previous two-terminal commands retain their syntax. The search command
will now refuse to run if the vehicle is still parked near the bottle. Return
to the doorway is a separate operation; if physically moved, localization must
be reinitialized to match reality before launching a task. Do not falsify RViz
pose while leaving the vehicle in another location.

One offline suite passed 35 checks, including wrong-map rejection, fixed-home
immutability, rejecting the bottle parking location, wrong heading, angle wrap
and arrival tolerances. CLI import/help and Python compilation passed. Evidence:
`logs/acceptance/objects_20261028/fixed_home_offline.log`. This change has not yet
had a physical departure/return test; no vehicle motion was initiated.

## Doorway region amendment

The user clarified that any parking spot within the doorway area is acceptable.
`departure_radius_m` in `tools/camera/fixed_search_home.json` is set to 0.60 m.
Departure membership checks XY only; live localization, safe-map clearance,
supervisor bounds and obstacle checks remain mandatory. The region does not
expand safe navigable space. The current estimated position 0.435 m from the
reference is inside it. Each task copies its actual live departure pose as its
return goal; arrival still requires 0.15 m and 0.20 rad tolerances. The reference
region never follows a parked vehicle outside the doorway.

One suite passed 41 tests, including region boundary, arbitrary departure
heading, rejection of bottle-area parking and precise return to actual departure.
No physical motion was performed. Evidence: doorway_region_offline.log.

### 2026-10-28: 行驶中瓶子候选停车观察

新启动的 `run_object_search.py` 在搜索路段中收到新鲜 bottle 框后，取消
NavigateToPose，等待动作终止并验证四轮停止，再检查目标。候选不额外
筛置信度、不要求深度；检测模型自身的输出阈值不变。最多两段各3秒
静止观察，中间最多一次15度的纯方位居中（不使用假定距离接近目标）。
确认和带地图坐标拍照仍需连续帧、可靠深度及原确认门槛。
未确认则继续当前观察点；该路段剩余部分不重复触发候选停车，并有15秒
候选冷却，避免持续误识别阻塞前进。返航及居中动作不被候选打断。
安全门控、返航策略不变。只修改脚本；已运行的进程需正常结束后重启
才生效，本次不自动启动车辆。离线通过不等于实车已验收。

### 2026-10-28: 彩色识别不再被深度配对阻塞

`detect_objects.py` 对最新有效彩色帧执行识别。只有同时间戳、同尺寸、
同光学坐标系的深度帧才用于测距，否则输出 `depth_matched=false`，
目标深度为 null。未配对深度不阻止候选检测；过期及未来时间戳图像
仍拒绝，搜索的2秒数据失联停车保护不变。最终确认和地图坐标拍照
仍要求有效深度。模型阈值、分辨率未调整。
诊断记录：`logs/acceptance/camera_gap_20261028/`。静止短时检查不能
证明运动中超时已消除；观察到彩色接收间断及较高内存占用，尚待关联。
