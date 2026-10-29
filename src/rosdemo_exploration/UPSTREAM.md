# Upstream and local integration

Source: https://github.com/robo-friends/m-explore-ros2

Pinned checkout: `326cf8a0b487c34246bb8f3326afbcd69576dc60` (2026-06-01).
Sparse checkout includes `explore` and `explore_lite_msgs`; no multirobot map merging.
Source lives in `../m_explore_ros2`, compiled locally on Jetson ARM64.
Upstream BSD license is retained in that repository.

Local ROS-only patch: `explore` adds `autostart` (upstream-compatible default true).
Our configuration sets it false, cancels the initial planning timer, and reports
paused without sending an initial goal. Planning callbacks respect paused state
so a late action result cannot create a new goal after pause. Resume still uses
the upstream `/explore/resume` interface. No firmware is changed.

The exact upstream commit and `git diff` patch are saved with setup evidence.
Do not replace the patched source with an unreviewed upstream checkout: upstream
starts generating goals immediately after connecting to Nav2.

SLAM runtime overlay: official `SteveMacenski/slam_toolbox` tag `2.6.10`,
commit `8293d21fe5c816d0405e0cc1f3eb46c70659c267`, in `../slam_toolbox`.
Opt-in patches backport current-time TF estimate broadcasting and admit scans
on translation OR normalized heading change. Both default false for upstream
compatibility; exploration explicitly enables them. No serialized graph or
sensor message layout/stamp changes. The apt package is retained. See
`../slam_toolbox/ROSDEMO_RUNTIME_PATCH.md` and its native regression test.
