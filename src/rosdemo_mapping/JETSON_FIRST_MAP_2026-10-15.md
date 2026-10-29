# Jetson 首次手动建图记录

日期：2026-10-15，Asia/Shanghai。

本轮已完成用户手动运动建图与文件保存。用户回复“完成”；未单独确认墙面对齐或重影程度，
因此不将此记录表述为地图精度、闭环质量或导航验收。

## 本轮运行

日志目录：`logs/mapping/mapping_trial_2026-10-15_141815/`。
系统 SLAM Toolbox 2.6.10、nav2_map_server 1.1.20，配置包在 Jetson 原生编译。
域 0、ROS_LOCALHOST_ONLY=0、Fast DDS；RViz 仅在 PC，键盘由用户在 Jetson / SSH 交互终端操作。
当前 launch 命令和 PID 见日志中的 `active_processes.json`。

复用既有正式定位与雷达启动入口，另启动 `rosdemo_mapping mapping.launch.py`。
底盘、EKF、模型、雷达监督器、SLAM 分工保持一致：
`/odom` 由 EKF 唯一发布，`/scan` 由监督器唯一发布，`/map` 由 SLAM 唯一发布。
首次静止快照确认完整 TF 可查询，新安装平移为
`base_link -> imu_link=(0,0,0.140)` m、`imu_link -> laser=(0.090,0,0.055)` m。

本轮恢复状态为 IMU `0x07`，有效偏置、无本次校准结果，正常通过门控。
没有再次校准或修改固件。初始约 5 秒静止窗口仍测得
gyro z 均值 0.0067066 rad/s、EKF yaw 变化约 +1.9135°，作为保留的残差记录；
本轮没有据此重复校准，也未宣称绝对航向精度通过。

用户以 0.04 m/s、0.20 rad/s 键盘参数完成手动建图。
地图边界从 303×188 栅格扩展，最终保存为 303×389 栅格、5 cm 分辨率。
边界尺寸含未知区域，不代表所有包围面积都已探索。
底盘完整本轮日志未出现 ERROR，停车后 IDLE、fault=NONE、controller_fault=NONE、
flags=0x0150，四轮 cps=0，保存前 `/cmd_vel` 发布者为零。
此前会话的 STATUS 超时和左后轮线缆事件不属于本轮“无 ERROR”结论的范围；旧日志保留。

## 保存结果

共同前缀：`/home/jetson/rosdemo_maps/first_map_2026-10-15_142829`。

| 文件 | 大小 | 用途 |
| --- | ---: | --- |
| `.yaml` | 145 B | 栅格地图元数据 |
| `.pgm` | 117882 B | 栅格图像 |
| `.posegraph` | 17752164 B | SLAM 位姿图 |
| `.data` | 1448926 B | 位姿图关联扫描数据 |

保存时小车已停车、键盘退出；使用的命令为：

```bash
ros2 run nav2_map_server map_saver_cli \
  -f /home/jetson/rosdemo_maps/first_map_2026-10-15_142829 \
  --ros-args -p save_map_timeout:=5.0
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph \
  "{filename: /home/jetson/rosdemo_maps/first_map_2026-10-15_142829}"
```

栅格保存命令成功，位姿图服务返回 `result=0`；四个文件均非空，PGM 可读取，
分辨率与元数据有效。文件 SHA256 与检查结果见 `saved_map_verification.json`。
本轮未额外执行位姿图重新加载、精度标定、导航或开机自启。

## 后续速度

用户希望稍微加快，下一次键盘直行参数采用 **0.06 m/s**，转向 **0.20 rad/s**。
这是下一次交互键盘的参数，不是已完成地图的实际采集速度；没有自动发送提速或运动命令。
后台底盘、雷达和 SLAM 按用户继续操作的意图保留运行。
