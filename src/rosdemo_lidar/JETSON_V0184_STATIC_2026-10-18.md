# Jetson RPLIDAR C1 静止扫描复测

日期：2026-10-18，Asia/Shanghai。\
设备：RPLIDAR C1，USB CP2102N。\
串口：`/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0` → `/dev/ttyUSB0`。

## 运行范围

本轮使用 ROS 域 97、`ROS_LOCALHOST_ONLY=1`，只启动 `rosdemo_lidar c1.launch.py`，没有启动底盘、EKF、TF、SLAM 或 Nav2。

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=97 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 launch rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

## 结果

证据目录：`~/rosdemo_jetson_ws/logs/acceptance/lidar_v0184_20261018/`。

- `/scan`：400 帧，约 `10.0047 Hz`；
- 每帧 720 个距离点，`frame_id=laser`；
- 源时间戳严格递增，最大源时间戳间隔约 `0.252 s`（启动初期），运行稳定后约 10 Hz；
- 有效距离点最少 588 个，最近有效距离约 0.679 m；
- `/scan` 与私有 `/_c1_raw_scan` 按源时间戳配对 400/400，全部字段一致；
- `/scan` 唯一发布者为 `/c1_supervisor`，原始扫描唯一发布者为 `/c1_driver/c1`；
- 诊断 `healthy=True`，`rejected_scans=0`，`forced_stops=0`；
- USB by-id 全程存在，驱动正常停止并释放串口。

静止扫描与官方驱动转发：**通过**。本轮不代表安装外参或建图验收通过。

## 下一步

先做一次独立域 USB 拔插恢复验收；通过后在 ROS 域 0 启动底盘、EKF、模型和 C1 雷达，再启动 `slam_toolbox` 做手动建图。暂不启动 Nav2 或开机自启。

