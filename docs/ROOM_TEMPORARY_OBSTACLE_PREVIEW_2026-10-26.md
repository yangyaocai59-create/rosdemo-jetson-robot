# 临时障碍停车与清除恢复：静止预览记录

日期：2026-10-26。结论：**实际雷达输入、隔离速度输出的停车拦截与清除恢复通过**。本轮没有驱动车辆，不计作运动中行人避障、任务重规划或陌生房间完整验收。

## 运行方式与配置

Jetson加载 `~/rosdemo_room_sessions/box_9x6_20261026_clearance_retry/map_002` 独立定位，底盘速度输入隔离到 `/relocalization/cmd_vel_disabled`。没有启动规划器、控制器、探索器，也没有发送导航目标。

单独运行现有速度平滑器、CollisionMonitor和scan_cmd_vel_guard。输入为 `/navigation/cmd_vel_raw`，预览输出为 `/navigation/cmd_vel_preview`；实际 `/cmd_vel` 没有发布者。沿用已验收nav2.yaml的停车多边形：车体坐标 x∈[-0.28,0.30]、y∈[-0.23,0.23]m，触发阈值max_points=2；雷达看门狗仍为0.35秒，未缩小停车框或放宽门控。预览指令为0.15m/s、0rad/s。

固件保持用户交付的0.19.1；不修改/烧录、不校准IMU、不清除故障。软件模块0.2.2。本轮新增的是诊断工具 `tools/nav_temporary_obstacle_preview.py`，没有修改自动建图的生产控制逻辑。

## 现场过程与结果

1. 首次用户报告18cm纸板摆好，但雷达停车区没有目标点、前方仍为约3m背景。因此preview_01按15秒观察超时判失败，保留原始证据，没有将其计作通过，也没有在未识别障碍时启动实车。初次未识别的具体原因未证实。
2. 用户将纸板重新放在前方约50cm并覆盖实际扫描高度。12帧扫描稳定识别到约0.553–0.571m的纸板回波，每帧近前方点约46–49个。确认目标可见后启动preview_02。
3. 用户将同一纸板移到约18cm，离开扫描区域。停车稳定确认窗口内，区域有17–24个点，预览线速度和角速度均为零。
4. 用户移走纸板并确认未碰车体。停车区点数归零，预览速度自动恢复到0.15m/s，不需要清故障、重新校准或再次发送启动服务。
5. 探针结束主动发送零，最终预览输出为零。全程四轮最大反馈0rad/s，实际/cmd_vel消息数0、发布者数0。

preview_02总历时约103.3秒。每个阶段要求连续稳定2秒；事件中的confirmation_to_stable约2秒是**稳定观察窗口，不是制动或恢复响应延迟测量**。摆放和移走过程发生在用户确认之前，不能据此精确推导真实刹车距离。

## 证据、收尾与边界

- 诊断目录：`~/rosdemo_jetson_ws/logs/acceptance/temporary_obstacle_20261026/`。
- `preview_01/result.json`保留首次未检出失败；`preview_02/result.json`、`samples.jsonl`、`events.json`记录成功三阶段。
- `placement_50cm_scan.json`、`visibility_verified.json`记录目标可见性；`preview_runtime.log`记录真实CollisionMonitor行为。
- `session.json`保存脚本与参数hash；`commands.txt`记录实际运行命令；`verification.json`记录验收核对。
- 同步雷达/里程计/IMU/TF/诊断bag：`~/rosdemo_room_sessions/localization_runs/obstacle_20261026_static/rosbag/`。预览速度另存JSONL，并未包含在该定位bag的话题清单中。
- 两个launch均正常退出0；录制收尾后才以只读方式检查SQLite，quick_check=ok。源地图四文件hash均未改变。底盘、雷达及预览进程已停止，可从原保存位置继续。

**后续仍需：** 实车行驶时的临时障碍停车/绕行及任务恢复、行人穿行场景、陌生房间完整探索。纸板静止预览只证明当前扫描进入停车区可拦截速度、清除后可恢复，不替代这些实车验收。
