# Jetson MPU6500 与 STM32 0.14.2 接入验收

日期：2026-10-14，Asia/Shanghai。环境：Jetson Orin Nano Super 8 GB，Ubuntu 22.04.5，
ROS 2 Humble，ARM64，JetPack 6.2 / L4T 36.4.3。

## 结论与范围

**本阶段通过：协议解码、单位转换、恢复后的校准门控、正式定位数据路径、
架空低速连续启停及 STM32 完全断电恢复。** 汇总 21 项检查全部通过。
现有 ROS 实现兼容交付协议，无需修改生产代码或重复扣除零偏。

四轮架空固定由用户现场确认；第一次五项动作、断电后的前进与后退均由用户操作，
轮向和停车反馈正常。架空转轮只验证轮向与启停，不代表车体实际距离、转向或航向精度验收。
静止偏航仍有残差，不能据此宣称更换 MPU6500 已消除漂移。

没有修改或烧录固件，没有重新校准，没有配置开机自启或接入 SLAM / Nav2。
测试结束时键盘发布者为空，底盘、模型发布器和 EKF 正常退出，STM32 串口已释放。

## 交付包与证据来源

原包：`/home/jetson/STM32_MPU6500_ROS_HANDOFF_0.14.2_VERIFIED_20261014.zip`。
SHA256：`d4042827fade11d4998b4e930bc741984ad9aaad23b53abae92953de0398fb0e`。

独立参考目录：`/home/jetson/firmware_reference/STM32_MPU6500_0.14.2_20261014/`。
包括安全解压的 `source_snapshot/`；没有向 ROS 工作区复制固件源码或构建产物。
交付清单 21 个文件、源码快照 320 个文件的 SHA256 校验均通过，
结果保存在参考目录的 `JETSON_IMPORT_VERIFICATION.json`。

已阅读 `README_FIRST.md` 与 `docs/STM32_MPU6500_BIAS_FLASH_HANDOFF_20261014.md`，
并核对协议、SPI IMU 服务、Python USB 参考解析器和相关交付日志。
固件版本按用户与交付说明确认为 `0.14.2-spi-mpu6500-bias-flash`，
构建时间 Oct 14 2026 18:26:57。当前 USB 协议 v1 不上报固件镜像版本或 Flash 零偏数值，
本机串口数据不能单独证明板载镜像 SHA256。

MPU6500 SPI、显式校准、Flash 保存和重启恢复的下位机验证采用已接受的工程师交付证据。
本机另行验证其恢复状态在 ROS 中能够正常使用；没有重复执行下位机校准或 Flash 保存测试。
工程师日志中的零偏 `[-38, 2, 68]` 仅为交付证据，未写入 ROS 配置或运行逻辑。

## ROS 解码与启动门控

核对现有 `rosdemo_base` 中 `protocol_v1.cpp`、`imu_calibration.cpp`、
`ros_messages.cpp`、`base_driver_node.cpp` 及正式定位 launch：

| 检查项 | 实际结果 |
| --- | --- |
| IMU 遥测 | 类型 `0x84`，46 字节，小端；字段顺序匹配下位机与 Python 参考解析器 |
| 角速度 | 下位机已扣除保存的零偏；ROS 仅将 mrad/s 乘以 0.001 转为 rad/s |
| 加速度 | mm/s² 乘以 0.001 转为 m/s²，保留重力；本阶段 EKF 不融合加速度 |
| 姿态 | 下位机未提供姿态，`orientation_covariance[0] = -1`，EKF 不融合姿态 |
| 恢复门控 | `state=2`，valid、bias、initialized 有效，且不处于校准中；接受 `0x07` |
| 校准结果位 | `cal_result=0` 不代表零偏失效，不要求本次启动产生校准成功结果 |
| 正式启动参数 | `command.require_calibrated_imu=true`，继续保留 USB 同步、STATUS 健康检查、STOP 与新指令门控 |
| 自动操作 | 启动不自动重校准，不自动保存 Flash，不硬编码交付零偏 |

IMU `flags=0x07` 与底盘 STATUS `flags=0x0150` 是不同消息中的字段，不能混用。
恢复后 `calibration_result_valid=false`、`calibration_last_success=false` 与
`gyro_bias_valid=true` 同时出现属于正常状态。

捕获的串口流通过 Jetson 原生 ROS C++ 解析和消息转换库重放：
2665 个 STATUS / WHEEL / IMU / ACK 帧与交付 Python 解析器逐字段一致；
恢复门控和 SI 转换检查通过。离线 `test_imu_calibration` 6 项、`test_ros_messages` 10 项通过。

## 先行只读验证

实际串口为：

```text
/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
→ /dev/ttyACM0，115200，jetson 用户可访问
```

正式驱动未运行、串口独占时采集 20 秒。只读阶段仅发送 25 个 `GET_STATUS (0x04)` 查询，
没有发送速度、STOP、清故障或校准命令；“只读”指无状态修改命令，并非完全不发送 USB 数据。

| 项目 | 结果 |
| --- | --- |
| STATUS | 222 帧，IDLE，无运行／控制器故障，`0x0150`，请求速度与轮速为零 |
| 轮反馈 | 400 帧，20 Hz；四轮计数始终 `[-1,-1,-3,0]`，四轮 cps 均零 |
| IMU | 2018 遥测帧；2001 个独立样本，另有 17 个内容相同的重复遥测 |
| 独立采样 | 样本序号步进 1、采样时间间隔 10 ms，100 Hz |
| IMU 状态 | READY，始终 `0x07`，累计／连续读错误为零 |
| 温度 | 28.170–28.242 °C；本次未验证温度补偿 |
| 协议 | 2715 有效帧，CRC、版本、长度、丢弃字节错误均零；MCU CRC／溢出／丢帧计数零 |

串口原始遥测帧率约 100.85 Hz 包含重复帧，不作为传感器独立采样频率。
现有 ROS 驱动按重复 IMU 时间戳去重；正式静止窗口的 ROS IMU 消息时间戳频率为 100 Hz。

## 正式运行与静止检查

两次都只启动一份以下 launch；它管理底盘、模型发布器及 EKF，不再单独启动底盘：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 launch --noninteractive rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

实际工具执行时清除旧 overlay 的 AMENT / COLCON / CMAKE / PYTHON / LD_LIBRARY 路径，
在无配置文件的 bash 中只 source `/opt/ros/humble` 与本机工作区。
使用本机既有 ARM64 构建及 ROS 库，没有使用交付包里的电脑 ROS build / install / 虚拟环境。

运行参数与图检查：`/wheel/odometry`、`/imu/data_raw` 仅由 `rosdemo_base_driver` 发布；
`/odom` 仅由 `rosdemo_ekf` 发布，底盘 `publish_tf=false`，EKF `publish_tf=true`。
`/tf` 还包含模型发布器的轮子关节边；里程计边是 `odom → base_footprint`。
模型固定边仅由既有 `robot_state_publisher` 发布。
两次运动记录分别有 8826/8826、2919/2919 对同时间戳 `/odom` 与里程计 TF 完全一致。

| 静止窗口 | IMU / 轮速 / EKF | IMU z 均值 rad/s | IMU 积分 / EKF yaw |
| --- | --- | --- | --- |
| 断电前 20 秒 | 100 / 20 / 50 Hz | −0.00029435 | −0.33719° / −0.33634° |
| 断电恢复后 10 秒 | 100 / 20 / 50 Hz | −0.00111389 | −0.63799° / −0.63775° |

两个静止窗口的轮速位置变化均为零，时间戳严格递增，数据有限。
积分与 EKF 同方向且接近，说明当前融合保留了输入角速度的残余误差，并未提供绝对航向约束。

## 架空连续启停与完全断电恢复

用户确认四轮架空、车体固定，可现场停车后，启动只订阅数据的观察工具；
用户在独立交互终端运行唯一键盘：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  -p linear_speed_m_s:=0.04 -p angular_speed_rad_s:=0.38
```

安排每项约 2 秒、k 停车后至少等 3 秒；实际按键时长以原始记录为准。
第一轮顺序：前进、再次前进、后退、左转轮向、右转轮向。用户反馈“全部完成 都正常”。
五次停车后均观察到 IDLE、请求为零且稳定后四轮反馈持续为零；
从第一条零命令到第一条四轮零反馈的观测间隔分别为
0.341、0.390、0.338、0.339、0.287 秒。这是消息采集间隔，不等于精确机械制动时间。

随后正常停止 ROS，确认串口释放。用户断开 USB 及其他 STM32 电源路径、确认断电后接回，
反馈“STM32 已断电重启并接回”。不重新烧录、不重新校准，Jetson 保持开机。
停止前最后 IMU 时间 2583478 ms，恢复后的首条 IMU 时间 54290 ms，确认计时已复位。
第二次启动再次 `motion gate ready`，只允许门控建立后的新指令；
恢复后 `0x07`、bias 有效、cal_result 无效、校准未进行、读错误零。

第二轮前进与后退各一次，用户反馈“都正常”。两次严格停车检查均通过，
四轮零反馈观测间隔分别为 0.352、0.352 秒；结束时 `/cmd_vel` 无发布者。
两轮连接、协议、底盘、IMU、EKF 诊断均为 OK；电源监测持续为已有
“仅监测电机总线，SOC 不可用”的 WARN，未将其误记为电池容量验收或故障。

## 命令与原始记录

日志目录：`/home/jetson/rosdemo_jetson_ws/logs/imu/mpu6500_0.14.2_2026-10-14/`。

| 文件 | 用途 |
| --- | --- |
| `read_only_capture.py`、`rx.bin`、`tx.bin`、`queries.json` | 查询采集逻辑与实际收发证据 |
| `readonly_result.json`、`reference_frames.json` | 原始遥测及只读检查结果 |
| `replay_ros_decoder.cpp`、`replay_build.log`、`ros_replay.json`、`decoder_comparison.json` | 本机 C++ 库解码、门控和消息转换核对 |
| `processes_1.json`、`processes_2.json`、`launch_1.log`、`launch_2.log` | 两次启动命令、PID 和完整 ROS 日志 |
| `runtime_1.json`、`runtime_2.json` | 实际发布者、运行参数与生命周期 |
| `live_static_1.json[l]`、`live_static_2.json[l]` | 静止频率、漂移、诊断和原始消息 |
| `motion_1.json[l]`、`motion_2.json[l]`、`motion_*_analysis.json` | 动作窗口、STOP、轮反馈、TF 一致性 |
| `shutdown_*.json`、`shutdown_*_check.json` | SIGINT、进程退出与串口释放 |
| `acceptance_summary.json` | 21 项本阶段检查和用户现场反馈 |

运行检查与分析的实际工具命令如下，输出路径按阶段分别编号：

```bash
python3 tools/localization_runtime_check.py --output <runtime_N.json>
python3 tools/localization_observer.py --duration 20 --sensor-depth 200 --output <live_static_1.json>
python3 tools/localization_observer.py --duration 10 --sensor-depth 200 --output <live_static_2.json>
python3 tools/localization_observer.py --duration 600 --sensor-depth 200 \
  --checkpoint-seconds 5 --checkpoint-tail 1000 --stop-file <motion_N.stop> --output <motion_N.json>
# 用户完成后创建对应 stop 文件，记录实际停止而不是等待完整 600 秒。
python3 tools/analyze_localization_motion.py <motion_N.jsonl> --output <motion_N_analysis.json>
build/rosdemo_base/test_imu_calibration
build/rosdemo_base/test_ros_messages
```

## 保留的限制与下一步

1. 校准恢复有效不等于角速度永远为零。两段短静止窗口存在不同残差；
   未做 MPU6500 长时间、温度变化或精度对比，不外推漂移速率。
2. 现有角速度方差 `4e-6`、加速度方差 `0.01` 沿用此前配置，未针对 MPU6500 重新辨识，
   本次不改数值，也不加入第二次零偏扣除或固定“验收补偿”。
3. 两轮运动记录 ROS IMU 约 99.983 Hz，最大源时间戳间隔 20 ms，无倒退；
   第一轮本机接收最大间隔约 150 ms，第二轮约 65 ms，不能记为严格无漏样或最坏时延已验收。
   原始重复遥测保留、驱动去重、通信错误及 MCU 丢帧计数零。
4. 后续先在地面验证 MPU6500 随车体实际转向的符号与融合响应，再做静止残差／温度记录，
   有需要时结合实测更新协方差。此建议未在本阶段自动执行。
   雷达随车运动的扫描与 TF 检查另行安排，仍暂不进入 SLAM / Nav2。

普通重启时保持正常恢复流程，不因 `bias=1、cal_result=0` 强制重校准。
下位机今后升级烧录按工程师最新交付流程执行；本记录没有授权修改或烧录固件。
