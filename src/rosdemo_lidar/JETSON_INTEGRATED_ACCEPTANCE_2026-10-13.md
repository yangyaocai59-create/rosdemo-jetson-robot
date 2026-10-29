# Jetson 正式定位与雷达手动联调验收

日期：2026-10-13，Asia/Shanghai。结论：同域手动静止联调通过。
范围为唯一发布者、TF 链连通性、扫描时间戳变换、既有校准门控和通信状态；
不包含运动中扫描验证、建图、导航、精确外参标定或开机自启。
测试已正常停止，STM32 和雷达串口均已释放。

## 启动与环境

启动前核对两条 by-id、读写权限、串口占用及进程，未发现已有底盘、EKF、雷达或模型发布进程。
ROS_DOMAIN_ID=0，ROS_LOCALHOST_ONLY=1，RMW_IMPLEMENTATION=rmw_fastrtps_cpp。
从清理旧 overlay 的 shell 加载本 Jetson 的系统 ROS 和 workspace。
本轮未改驱动／融合配置，未安装软件或沿用电脑构建产物。

两个独立终端均先执行：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
```

终端 A：

```bash
ros2 launch --noninteractive rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

终端 B：

```bash
ros2 launch --noninteractive rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

A 已包含底盘、EKF 和模型发布器，不额外启动 base_driver、display 或静态 TF 节点。
B 的监督器独占管理官方驱动，不再启动第二份 sllidar_ros2。
本轮没有 `/cmd_vel` 发布者，没有执行运动或校准服务。
底盘启动正常执行会话同步 STOP，只有之后新收到的速度命令才可运动。

## 唯一发布者与 TF

| 输出 | 实际唯一负责节点 | 检查结果 |
| --- | --- | --- |
| `/odom` | `/rosdemo_ekf` | 通过 |
| `/wheel/odometry` | `/rosdemo_base_driver` | 通过 |
| `/imu/data_raw` | `/rosdemo_base_driver` | 通过 |
| `/scan` | `/c1_supervisor` | 通过 |
| `/_c1_raw_scan` | `/c1_driver/c1` | 通过 |
| `odom → base_footprint` | `/rosdemo_ekf` | 实际 TF 消息 GID 对应 EKF，444 条 |
| 固定 TF（含 `imu_link → laser`） | `/robot_state_publisher` | 唯一 `/tf_static` 发布者 |

`/tf` 有两个话题发布者是预期结果：模型发布器负责四个轮子关节，EKF 负责里程计边。
C++ GID 观测确认模型发布器每个轮子边约 200 条，没有发布 `odom → base_footprint`。
不能仅以 `/tf` 话题发布者数量判断重复里程计 TF。
30 秒记录中 1500 对同时间戳 `/odom` 与里程计 TF 的 frame、child、位置、yaw 全部一致，
无未匹配记录或差异。

实际 TF 链：

```text
odom → base_footprint → base_link → imu_link → laser
```

固定部分：`base_footprint → base_link` 上移 0.0325 m，
`base_link → imu_link` 上移 0.100 m，
`imu_link → laser` 平移 `(0.040, 0, 0.035)` m、yaw=pi。
组合 `base_link → laser` 为 `(0.040, 0, 0.135)` m、yaw=pi。
平移保持用户认可的暂定值，不写作实测外参。

## 频率、时间戳与静止数据

| 数据 | 采样数量 | 源时间戳频率 |
| --- | --- | --- |
| `/odom` | 1500 | 50 Hz |
| `/wheel/odometry` | 600 | 20 Hz |
| `/imu/data_raw` | 3002 | 100 Hz |
| `/scan`（另一个约 30 秒观测窗） | 300 | 10.007 Hz |

全部观测源时间戳严格递增，数据使用系统时钟。
扫描 frame 为 `laser`，每帧 720 点，最大观测消息年龄约 0.10525 秒。
订阅器刚启动时首帧扫描早于其 TF 缓存起点，出现一次向过去外推失败，原文保留。
排除预先指定的前 2 秒缓存预热后，280/280 帧按扫描的精确源时间戳查询
`odom → laser` 成功；返回 TF 时间戳与请求一致，未用 latest 查询掩盖时序问题。

静止观测中轮子关节角度变化和速度均为零，原始／融合位置变化均为零。
融合 yaw 约增加 0.61624°／30 秒，IMU 积分约 0.61937°，
说明既有陀螺零偏残余仍存在；本轮没有用雷达修正定位或声称消除静止偏航漂移。
协方差全部有限，最大侧向速度方差约 0.0015774；
绝对位置／航向没有绝对观测约束，相关方差仍随时间增长，未做虚假压低。

## 校准门控、USB 与诊断

读取实际运行参数：底盘 `publish_tf=false`，
`command.require_calibrated_imu=true`；EKF `publish_tf=true`、50 Hz、two_d_mode=true，
融合 `/wheel/odometry` 的 vx／vy 和 `/imu/data_raw` 的 wz。
底盘生命周期 active，只有一份底盘与一份 EKF，无影子 EKF 输出。
基础 YAML 中的默认门控值由正式 launch 覆盖，结论依据运行参数而非只看 YAML。

底盘诊断：USB connected／synchronized=true，IDLE、请求速度为零、flags=0x0150；
无运行故障、控制器故障或锁定急停。IMU READY、gyro_bias_valid=true、read_errors=0。
校准结果标志未报告本会话新校准成功，本轮使用已有有效偏置，没有重复标定。
CRC、版本、长度、ACK、解析、MCU rx_overflow／tx_drop 错误均为零。
协议诊断仍报告 `timestamp_duplicates` 累计计数（定位观测末为 134），
未将其抹掉或写成零；timestamp_regressions=0，发布的传感器时间戳无回退或重复。
雷达 healthy=True、generation=1、rejected_scans=0、forced_stops=0。

电机母线诊断级别为 WARN，原因为该监测不提供电池 SOC；
当时约 10.857 V，不能由它推断电池百分比或将其等同低电量故障。
EKF 滤波和频率诊断正常。

## 退出与证据

对核对过命令行的两个 launch 发送 SIGINT。
底盘在退出时执行 STOP，底盘、EKF、模型发布器均 cleanly exited；
雷达驱动打印 Stop motor、监督器正常退出，没有 SIGTERM／SIGKILL 升级。
最终域 0 的扫描、里程计、IMU、TF、cmd_vel 话题无发布者，
`fuser /dev/ttyACM0 /dev/ttyUSB0` 没有占用者。

日志目录：`logs/lidar/integrated_2026-10-13_172452/`。
主要文件：`localization.log`、`lidar.log`、`processes.json`、`runtime.json`、
`localization.json`／`.jsonl`、`tf_sources.log`、`odom_tf_comparison.json`、
`check_scan_tf.py`、`scan_tf_result.json`、`scan_tf_samples.json`、
`scan_tf_diagnostics.json`、`shutdown_request.json`、`shutdown_check.json`。

只读检查命令（同样加载上述 ROS 环境）：

```bash
python3 tools/localization_runtime_check.py \
  --output logs/lidar/integrated_2026-10-13_172452/runtime.json
tools/.bin/tf_source_observer
python3 tools/localization_observer.py --duration 30 --sensor-depth 200 \
  --output logs/lidar/integrated_2026-10-13_172452/localization.json
python3 logs/lidar/integrated_2026-10-13_172452/check_scan_tf.py
```

以上为本次已执行的命令，复测需更换输出目录，以免覆盖原始证据。
本轮只增加观测脚本／结果和验收文档，没有修改固件、驱动或 EKF 行为。
下一步建议先用 RViz 叠加模型、扫描与里程计，再由用户低速操作验证移动中的扫描方向和 TF；
之后另行开展手动 SLAM，导航与自启继续后置。
