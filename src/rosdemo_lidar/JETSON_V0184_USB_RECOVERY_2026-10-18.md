# Jetson RPLIDAR C1 USB 拔插恢复验收

日期：2026-10-18，Asia/Shanghai。\
ROS 域：97，`ROS_LOCALHOST_ONLY=1`。\
STM32 USB 全程保持连接；只拔插 RPLIDAR C1。

## 设备

`/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0` → `/dev/ttyUSB0`。

## 过程与结果

证据目录：`~/rosdemo_jetson_ws/logs/acceptance/lidar_v0184_usb_recovery_20261018/`。

1. 第 1 代驱动稳定运行，收到 466 帧；
2. 雷达 USB 拔出后，by-id 消失，旧驱动以退出码 0 结束，监督器进入 `WAIT_DEVICE`，没有强制清理；
3. USB 插回后，同一 by-id 恢复，监督器启动第 2 代驱动；
4. 重新收到新扫描，诊断恢复 `healthy=True`，`accepted_scans` 继续增加，`rejected_scans=0`；
5. `/scan` 与 `/_c1_raw_scan` 按源时间戳配对 620/620，全部字段一致；
6. 测试结束后驱动正常停止，雷达串口释放。

拔插检测、旧进程退出、自动恢复和数据转发：**通过**。

整段恢复窗口跨越拔插空档，整体平均频率受空档影响；恢复前后各自扫描频率仍约 10 Hz。该测试只验证雷达 USB 恢复，不代表 SLAM 或导航验收。

## 下一步

在 ROS 域 0 启动底盘＋EKF＋模型和唯一 C1 雷达驱动，先观察 `/scan`、`/odom`、TF 的联合输入；随后启动 `slam_toolbox` 做手动建图。暂不启动 Nav2 或开机自启。

