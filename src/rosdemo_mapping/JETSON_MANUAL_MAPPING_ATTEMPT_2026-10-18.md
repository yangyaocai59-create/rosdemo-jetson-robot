# Jetson v0.18.4 手动建图首轮记录

日期：2026-10-18，Asia/Shanghai。\
固件：STM32 `v0.18.4-wheel-speed-breakaway`。\
范围：底盘＋EKF＋C1＋`slam_toolbox`，未启动 Nav2。

## 输入与启动

- `/scan` 唯一发布者：`c1_supervisor`；
- `/odom` 唯一发布者：`rosdemo_ekf`；
- `odom→base_footprint` 唯一来自 EKF；
- `map→odom` 来自 `slam_toolbox`；
- 最新 TF：`base_link→imu_link=(0,0,0.140)` m，`imu_link→laser=(0.090,0,0.055)` m，yaw=`pi`；
- `slam_toolbox` 参数：5 cm 分辨率、`minimum_travel_distance=0.0`、`minimum_time_interval=0.5`；
- 记录期间没有其他 `/cmd_vel` 发布者。

## 手动路线记录

证据目录：

`~/rosdemo_jetson_ws/logs/acceptance/slam_manual_mapping_20261018/`

- 记录约 4.8 分钟；
- `/scan` 2874 帧，`/odom` 14340 条，IMU 28677 条；
- `/map` 更新 144 次；
- 遥控运动指令已结束并退出，底盘最终停车；
- 地图栅格尺寸 `353×235`，分辨率 `0.05 m/pixel`；
- 栅格图和位姿图均已保存为新前缀：
  `~/rosdemo_maps/manual_map_v0184_20261018.*`

## 结果判定

保存动作：**通过**。\
地图数据存在：**通过**。\
建图质量：**暂不通过**。

栅格图出现明显放射状重复扫描，墙体闭合和环境轮廓不够可靠，因此这份地图不作为后续定位地图。没有启动或验收 `localization.launch.py`，也没有接入 Nav2。

## 下一步

先保持当前软件版本不变，做一轮更短、更规则的闭环路线：沿同一面墙低速直行，按已标记的 90°方向转弯，量两处墙间距离并回到起点附近。过程中在 RViz 同时观察 `/scan` 与地图墙面；若仍出现放射状重复，下一步优先检查 `/scan` 的订阅 QoS 与激光安装 yaw／时间同步，再调整 SLAM 参数。确认墙体闭合和尺寸后，才保存“可定位地图”。

