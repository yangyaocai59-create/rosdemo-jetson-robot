# Jetson 地面转向与 PC RViz 联调

2026-10-14，Asia/Shanghai。STM32 0.14.2 / SPI MPU6500 / RPLIDAR C1M1-R2。

结论：本次简短地面转向联调通过。IMU 与融合里程计转向符号一致，停车反馈正常；
运动期间扫描源时间戳的 TF 查询通过，用户确认实车与 PC RViz 表现正常。
没有追加长时间静止、重启或重复启停测试，没有更改驱动、融合参数或固件。

## 执行过程

用户确认小车已落地、周围有转向空间、雷达已连接并准备 PC RViz 后，
在域 0、`ROS_LOCALHOST_ONLY=0`、Fast DDS 环境中启动唯一正式定位及雷达监督器：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp

# 两个独立终端分别执行；正式定位已包含底盘与模型发布器。
ros2 launch --noninteractive rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00

ros2 launch --noninteractive rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

两条串口权限正常、启动前未占用。实际运行参数确认底盘校准门控启用、
底盘不发布里程计 TF，EKF 唯一发布 `/odom`，雷达监督器唯一发布 `/scan`。
启动同步 STOP 和新命令门控正常，IMU 使用恢复后的 `0x07`，未重新校准。

PC 本机使用既有 `~/rosdemo_rviz/jetson_remote.rviz`，域 0、Fast DDS，Fixed Frame 为 `odom`。
Jetson 没有启动可视化。用户在 Jetson 交互终端运行：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  -p linear_speed_m_s:=0.04 -p angular_speed_rad_s:=0.38
```

安排一次 j 左转、k 停车、等待后退出键盘。实际记录分为两段同向指令：
一个很短的左转段和随后主左转段，按实际日志保留，没有为了凑动作数量要求重测。
用户对实车左转／停车、模型同向转动、墙面激光大致稳定及无明显跳变／TF 报错的反馈为“正常”。
这部分图形显示结论来自用户现场观察，未作为 PC 帧率或网络时延测量。

## 数据结果

| 项目 | 结果 |
| --- | --- |
| 短左转段 | 轮速 yaw +2.05°，IMU 积分 +1.7406°，EKF yaw +1.7427° |
| 主左转段 | 轮速 yaw +36.54°，IMU 积分 +34.1228°，EKF yaw +34.1213° |
| 停车 | 两段之后均为 IDLE、请求为零，稳定后四轮反馈持续为零 |
| 零命令至首条四轮零反馈 | 约 0.381 秒与 0.330 秒；为消息观测间隔 |
| 里程计 TF | 6538/6538 对同时间戳 `/odom` 与 `odom → base_footprint` 姿态完全相同 |
| 扫描 | 1338 帧，约 10.009 Hz，时间戳严格递增，frame 为 `laser` |
| 精确源时间戳 TF | 预先规定的前 2 秒缓存预热后，1318/1318 帧查询 `odom → laser` 成功 |
| 预热情况 | 首段缓存尚未建立时有 1 帧查询失败，原始记录保留 |
| 本机收到扫描时的消息年龄 | 最大约 0.107 秒；不是 PC 端到端时延 |
| 雷达状态 | healthy，generation=1，rejected_scans=0，forced_stops=0 |
| 诊断 | USB、协议、底盘、IMU、EKF、雷达均 OK；已有“电机母线监测无 SOC”提示仍为 WARN |

主转向段约 2.42° 的轮速／陀螺差异保留，不在单次动作上调整轮距或陀螺比例。
本次没有外部角度基准，结论为方向与融合响应正确，不是绝对转角精度标定。
雷达平移外参仍为用户此前认可的暂定值；本次未改 TF，也未宣称长期静止漂移已解决。

## 记录与结束状态

日志目录：`logs/lidar/ground_turn_2026-10-14_195435/`。
定位观察约 130.77 秒、扫描观察约 133.69 秒，包含等待用户操作和反馈的时间，
不是额外安排的两分钟运动或静止测试。

- `plan.json`、`processes.json`：连接、启动环境与命令。
- `localization.log`、`lidar.log`、`runtime.json`：运行日志、门控与实际参数。
- `motion.json` / `.jsonl`、`motion_analysis.json`：转向、停车及 odom / TF 数据。
- `check_scan_tf.py`、`scan_tf_result.json`、`scan_tf_samples.json`、`scan_tf_diagnostics.json`：扫描 TF 检查与原始结果。
- `shutdown_request.json`、`shutdown_check.json`：正常停止和串口释放结果。

结束记录时 `/cmd_vel` 无发布者。随后对两份已核对 PID 的 launch 发送 SIGINT，
正常退出并释放底盘和雷达串口。没有启动 SLAM / Nav2 或配置自启。
下一阶段可准备手动建图配置，开始实际建图前再确定用户希望采用的建图流程。
