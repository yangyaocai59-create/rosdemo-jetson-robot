# Jetson / STM32 0.19.1：部署驱动核对与地面左转记录

日期：2026-10-23。本轮仅做源码/实际部署核对、静止数据路径验证、一次用户手动左转。
**数据路径、左转连续性和停车通过；角度精度未验收；不进入 SLAM / Nav2。**

## 版本与证据入口

- STM32 仓库：<https://github.com/yangyaocai59-create/rosDemo-stm32-chassis>。
- 分支 `work/unified-wheel-control`，标签 `delivery-v0.19.1-20261023`。
- 交接提交 `a68b395855eb30e1bc960eb645fe956e3494a227`，独立只读参考工作树 `/home/jetson/firmware_reference/rosDemo-stm32-chassis-0.19.1`。
- 入口 `docs/stm32_evidence/2026-10-23-v0191-calibration-repeat-right/README.md`；44 个交付证据文件校验无不符。
- 实板固件为 0.19.1-effective-track-candidate，由用户/下位机工程师声明已烧录；本轮没有通过烧录读回验证版本，也没有修改或烧录固件。
- 全部本机证据：`/home/jetson/rosdemo_jetson_ws/logs/acceptance/v0191_ros_driver_audit_20261023_182125/`。
- Jetson：Ubuntu 22.04 / ROS 2 Humble / ARM64；本轮实际软件包版本见证据 `deployment_snapshot.json`。

此前 2026-10-19 的报告对应旧固件，不应把当时的欠速结果当成本版本的结果。

## 实际部署驱动核对

启动前旧检查点记录的 36 个关键文件均吻合。随后链接原来部署的静态库，离线重放交付包的 USB 原始帧，并用独立 Python CRC/struct/数学实现交叉核对。

| 项目 | 实际实现/参数 | 结果 |
|---|---|---|
| 四轮顺序 | LF、LR、RF、RR；有符号 int64 累计计数 | 重放与逐帧联合检查通过 |
| 计数方向 | MCU 方向归一化，物理前进为正 | 左转左轮负、右轮正 |
| 轮径/CPR | 0.065 m / 1560 count/rev | 与交付一致 |
| 转向有效轮距 | 运行时 `geometry.track_width_m=0.395` | 与 MCU 有效轮距一致 |
| 物理轮距 | 交付代码 0.210 m | 未代替有效轮距参与 ROS 转向积分 |
| 轮式位姿 | 每轮累计计数差 → 左右侧平均 → 米 → 单次积分 | 无重复积分，无额外转角倍率 |
| 轮式速度 | 滤波 count/s → m/s、rad/s | 不再叠加到计数位姿 |
| `/cmd_vel` | m/s、rad/s 各乘 1000 成 MCU 单位 | 不在 ROS 再套一遍轮距分配 |
| RAW v2 | `(gyro_raw - bias_milli_raw/1000.0)/(gyro_sensitivity_x10/10.0)*pi/180` | 每样本只扣一次当前 bias |
| 校准门控 | 运行时 require_calibrated_imu=true | bias 有效、cal_result 无本次结果可正常恢复；未自动校准 |
| EKF | 轮式 vx、vy；IMU wz；不融合绝对 IMU yaw/线加速度 | 与现有配置一致 |
| 输出归属 | `/odom` 和 odom→base_footprint 由 EKF；底盘输出 `/wheel/odometry`、不发里程计 TF | 无重复发布 |

离线重放交付 USB 证据：left_repeat 1308 帧轮式转角 +350.6012658°，right 1309 帧 −348.9778481°，与交付计算吻合。计数、轮关节单位及里程计最大数学差小于 8e-15。该结果验证部署代码路径，不能替代本机外部角度实测。

## ROS 修改与验证

为保存完整四轮计数，仅新增默认关闭的 `wheel.raw_capture_path`，详见 [记录说明](../src/rosdemo_base/docs/WHEEL_RAW_CAPTURE.md)。原数学静态库哈希保持不变；没有修改几何、命令、安全超时或 IMU 修正值。

- 原驱动 SHA256：`f1b4cf38b905fb4bdbbec2cde6d723d14297c69dc9ca684d0a942017d091bea9`。
- 新驱动 SHA256：`d06fc8aa1ce9050f4ce7d991594db5685f3312426c8cfb125f78ce588e28da4f`。
- 本机编译：`colcon build --base-paths src --packages-select rosdemo_base --symlink-install`，通过。
- 测试：`colcon test --packages-select rosdemo_base`，19 个 CTest 分组通过；`colcon test-result` 为 238 项、0 错误、0 失败、28 跳过。
- 原源码、原二进制/静态库、修改补丁、构建及测试日志均保存在证据目录。

## 本机启动、静止与采集

STM32 使用 `/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00`，与 CP2102 雷达串口区分。本轮没有打开 CH340 调试口；没有复位、校准、清故障、烧录，也没有启动雷达/SLAM/Nav2。

实际执行命令与完整参数保存在 `active_session.json`、`base_capture.launch.py`、`capture_parameters.yaml`。基于已 source 的 Humble 和本机 install，使用域 0、非 localhost、Fast DDS UDP 配置启动唯一底盘/EKF/模型；base launch 显式覆盖 `publish_tf=false`、`odom_topic=/wheel/odometry`、`require_calibrated_imu=true`。以 `runtime_audit.json` 为生效参数依据，不能仅看参数文件中的默认值。

采集包含 rosbag 的 `/cmd_vel`、`/joint_states`、`/wheel/odometry`、`/imu/data_raw`、`/odom`、TF、诊断，以及独立 JSONL 的原始四轮累计计数/速度和 RAW v2。完整命令见 `active_session.json` 与采集脚本。

30 秒静止数据：2997 个 ROS IMU 样本、600 个轮式样本；四轮累计计数不变、速度为零；RAW v2 与 ROS 转换逐样本吻合；bias=有效、无校准进行中，门控 READY。此阶段 z 均值约 −0.305°/分钟，仅作为短窗口数据路径验证，不是长期漂移性能。

## 手动左转结果

PC 使用 `pc_keyboard_teleop.py`，参数 linear_speed_m_s=0.04、angular_speed_rad_s=0.20。原计划按 j 约 3 秒；**实际收到单段非零指令 28.824 秒**，不能按 3 秒计算。
用户反馈：左转连续、停车正常、遥控已退出，目测约 360°。没有可靠量角参照，因此该目测不作为标定真值。

以起转前约 0.5 秒至零指令后约 2 秒为共同窗口，并将边界对齐到原始轮反馈时间，包含起步与停稳过程：

| 数据 | 结果 |
|---|---:|
| 单段非零 `/cmd_vel` | vx=0，wz=+0.20 rad/s，28.8241236 s |
| 指令时长积分（仅作参考） | 330.3001° |
| 共同源时间窗口 | 2754622–2786022 ms，31.400 s |
| 原始四轮增量 LF/LR/RF/RR | −8753 / −8787 / +8909 / +8762 count |
| 原始计数独立计算轮式转角 | +334.28165° |
| ROS 轮式位姿解缠转角 | +334.28165° |
| RAW v2 独立角速度积分 | +359.16094° |
| ROS IMU 角速度积分 | +359.16094° |
| EKF 位姿解缠转角 | +359.16922° |
| IMU 比轮式多 | 24.87930°；以轮式为分母为 7.4426% |
| 轮式比 IMU 少 | 以 IMU 为分母为 6.9271% |

整个约 161 秒观察记录的 IMU 累计为 359.77°、EKF 为 359.78°；它们包含额外静止时间，不能拿来代替上述共同窗口运动结果。EKF 主要使用 IMU wz，接近 IMU 是配置预期，不构成独立真值。

逐帧核对 16119 个 ROS IMU、3224 个 joint_states、3224 个轮式 odom：

- 原始计数与 ROS 解缠角差约 4.4e-15 rad；关节位置/速度及 wheel twist 与独立计算吻合。
- IMU 每样本角速度转换最大差约 5.6e-17 rad/s。epoch 浮点秒序列化有最多 0.238 µs 差，同一 ROS 时间戳下两套积分差为 0；无需任何角度修正。
- 共同窗口 RAW v2 唯一样本计数连续，3139 个相邻步长均为 1；读错误、连续错误为 0，温度 29.177–29.258°C。
- 29 个每秒记录的 ACTIVE 状态都为 requested=(0,200)，其覆盖区间的实际 bias 唯一值为 `[-53582,12983,145235]` milli-RAW。该项是采样状态范围内证据，不宣称记录了每一控制周期的内部目标/PWM。
- 动作期间主机 `/cmd_vel` 最大接收间隔约 74.4 ms；CRC/版本/长度/拒绝/溢出/回退计数为 0。正常停车对应的 STOP 日志不当作运行故障。
- 最终四轮 CPS 全零、STATUS IDLE/NONE、零请求、显式 STOP，`/cmd_vel` 发布者为 0；用户确认遥控已退出。

转前/转后各 13 秒静止均值约 +0.013 / +0.460°/分钟，只用于上下文，未据此扣除偏置、重新校准或声明长期性能。

## 判定与下一步

**通过：** 原始计数解码、四轮映射/单位/方向、单次计数积分、当前有效轮距的部署一致性、RAW v2 单次偏置换算、唯一里程计输出、此次左转连续性及停车。

**未通过精度验收：** 轮式和 IMU 在本轮仍有约 7.44% 差异，且无可靠外部角度参照。该差异不能归为 ROS 额外倍率，也不能据目测断言 IMU 绝对正确；有效轮距/地面侧滑、IMU 运动尺度或参考误差仍需外部参照区分。当前不改 0.395 m 轮距、轮径或 IMU 倍率，不要求烧录固件。

下一步先取得可靠外部方向/角度参照，再安排左右方向对照；若暂时没有参照，本阶段停在“手动联调数据路径通过、角度精度待验收”，不盲目追加转圈。

底盘、EKF 和采集进程均已正常停止，rosbag metadata 已落盘。旧地图和 2026-10-19 检查点保留；本轮转动车体且未运行地图定位，旧检查点位姿不代表当前车位。新增日志代码也使旧检查点驱动哈希不再匹配，恢复前需核对新版本与重新定位，不能直接使用 `--same-pose` 或绕过校验。

复算命令（Jetson，只读，不启动硬件）：

```bash
python3 ~/rosdemo_jetson_ws/logs/acceptance/v0191_ros_driver_audit_20261023_182125/analyze_manual.py
```

原始数据、分析程序、软件版本、命令和 SHA256 清单见证据目录；本轮未上传 GitHub。
