# Jetson 手动正式切换验收记录

后续 10 分钟观察发现旧配置遗漏侧向速度约束，协方差持续放大；
因此本记录保留为旧配置的启动、所有权、门控和短时运动历史结果，
不能作为新发现问题的稳定性证明。
最新修正与复测见
[10 分钟稳定性记录](JETSON_STABILITY_10MIN_2026-10-12.md)。

日期：2026-10-12。设备：Jetson Orin Nano Super 8 GB，Ubuntu 22.04.5、
ROS 2 Humble、JetPack 6.2／L4T 36.4.3，ARM64。
工作区：`/home/jetson/rosdemo_jetson_ws`。

结论：手动正式切换验收通过。已完成单一 `/odom`、单一里程计 TF、
校准门控、连续启停及一次正式 ROS launch 重启的验收。
正式 launch 保持手动运行，键盘已退出，小车 IDLE、请求速度及四轮反馈均为零。
没有安装或启用开机服务，没有接入导航，也没有修改或烧录 STM32 固件。

## 证据与验收条件

本次证据位于工作区 `logs/localization/authoritative_2026-10-12/`。
`acceptance_summary.json` 的 `passed=true`；原始逐条数据、运行参数、
实际 TF 来源、启动日志和分析结果一并保留。

| 验收项 | 实测结果 |
| --- | --- |
| `/odom` 唯一发布者 | `rosdemo_ekf`，首次启动、重启后和最终检查均一致 |
| 原始轮速 | `/wheel/odometry` 仅由 `rosdemo_base_driver` 发布，正式 EKF 为其订阅者 |
| 里程计 TF 唯一来源 | `odom → base_footprint` 仅来自 `rosdemo_ekf` |
| 底盘 TF 参数 | `publish_tf=false` |
| 校准门控参数 | `command.require_calibrated_imu=true` |
| 正式 EKF 参数 | `publish_tf=true`，`odom0=/wheel/odometry`，`imu0=/imu/data_raw` |
| 影子输出 | `/odometry/filtered_shadow` 没有发布者和消息 |
| 静止 | 60 秒，位置变化 0 m，融合偏航变化 −0.4085° |
| 连续启停 | 两轮共 7 组运动，均确认停车后 IDLE、四轮零速 |
| 重启无旧指令 | 无键盘发布者的 20 秒观察中没有速度指令，四轮全程零速 |
| 校准门控负例 | 隔离域和伪串口的 5 项集成检查通过 |
| 实车观察 | 操作者确认每次能启动、方向正常、运动和停车正常，键盘已退出 |
| 服务与导航 | 两个底盘服务均未安装、未运行；未启动导航 |

“重启”在这里指停止并重新启动正式 ROS launch，包含底盘、模型节点和 EKF。
本次未执行 Jetson 整机重启、STM32 复位或车辆断电验收。

## 启动前检查与手动切换

启动前检查实际进程、串口和 ROS 图：旧底盘、影子 EKF、正式 EKF、
速度指令发布者及串口占用均不存在。两个 systemd 单元均未安装。
`robot_localization` 来自 `/opt/ros/humble`，项目包来自本机工作区；
使用上一阶段已在 Jetson 构建并检查通过的源码产物，没有使用电脑构建目录或虚拟环境。

相关实际命令：

```bash
ls -l /dev/serial/by-id/
fuser /dev/ttyACM0
ps -C rosdemo_base_driver,ekf_node -o pid,ppid,comm,args
systemctl is-active rosdemo-base.service rosdemo-localized-base.service
```

每个实车终端使用相同环境：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=1
```

仅启动这一份正式 launch；它已包含底盘和模型节点：

```bash
ros2 launch rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

随后通过只读工具查询实际运行参数、生命周期和发布／订阅关系：

```bash
python3 ~/rosdemo_jetson_ws/tools/localization_runtime_check.py \
  --output ~/rosdemo_jetson_ws/logs/localization/authoritative_2026-10-12/ownership_1.json
```

结果 `ownership_ok=true`。底盘 lifecycle 为 active，只有一个底盘节点和一个正式 EKF；
两个节点 `use_sim_time=false`。底盘不再拥有 `/odom` 或里程计 TF。
`ownership_before_restart.json`、`ownership_2.json` 和 `ownership_final.json`
保留后续检查结果，最终检查还确认 EKF 订阅了原始轮速和 IMU，键盘发布者为零。

## IMU 校准和门控

实车初始 IMU 标志为 `0x07`：数据有效、已初始化、已有有效零偏。
因此正式模式在握手、安全 IDLE 和 IMU 条件满足后允许接收新的指令。
门控要求有效零偏，不要求每次启动都重新校准。

小车已在地面稳定静止，四轮反馈零速，执行了一次显式校准：

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```

返回 `success=True`，日志记录校准期间 `/cmd_vel` 被禁止；
完成后 IMU 为 `0x37`，驱动重建 USB 会话、发送 STOP、清除旧命令，并要求新指令。
实车没有人为清除已保存的零偏，也没有注入错误遥测。

为实际验证零偏无效时的拒绝行为，使用当前已安装的底盘二进制，
在 ROS 域 174 和 `/dev/pts/...` 伪串口上运行隔离集成检查：

```bash
ROS_DOMAIN_ID=174 ROS_LOCALHOST_ONLY=1 \
python3 ~/rosdemo_jetson_ws/tools/check_calibration_gate.py \
  --output ~/rosdemo_jetson_ws/logs/localization/authoritative_2026-10-12/calibration_gate_isolated.json
```

该工具只创建伪终端，不打开真实 STM32；速度话题是独立的
`/calibration_gate_test/cmd_vel`。以下 5 项均通过：

1. IMU `0x05`、零偏无效时，非零 ROS 指令没有成为串口速度帧。
2. 切换到有效零偏 `0x07` 后，旧指令没有重放。
3. 校准条件满足后收到新的指令，才产生模拟串口速度帧。
4. 运行中丢失有效零偏，再次阻止速度帧。
5. 零偏恢复后，已经触发的安全锁定仍保持，需要明确重建会话。

负例的 ERROR 日志属于隔离测试的预期安全锁定，不能当作实车故障。
实车启动、校准、运动和重启日志未出现安全锁定或 ERROR。

## 静止与真实 TF 来源

显式校准后，在无速度指令发布者时记录 60 秒：

```bash
python3 ~/rosdemo_jetson_ws/tools/localization_observer.py --duration 60 \
  --output ~/rosdemo_jetson_ws/logs/localization/authoritative_2026-10-12/stationary.json
```

| 观测 | 消息数 | 接收频率 | 位置变化 | 偏航变化 |
| --- | ---: | ---: | ---: | ---: |
| 正式 `/odom` | 3001 | 49.9998 Hz | 0 m | −0.408483° |
| `/wheel/odometry` | 1200 | 20.0011 Hz | 0 m | 0° |
| `/imu/data_raw` | 6000 | 100.0067 Hz | — | — |
| `odom → base_footprint` TF | 3000 | 50.0000 Hz | 0 m | −0.409053° |

TF 和里程计表中净角度的微小差异来自采样首尾不同；
在运动记录中另按相同时间戳比较位姿，结果一致。

只读 C++ 订阅使用消息发布者 GID 核实 TF 来源，而非仅查看话题端点数量：

```bash
~/rosdemo_jetson_ws/tools/.bin/tf_source_observer
```

首次观察收到正式 EKF 的 499 条里程计变换；重启后观察收到 377 条，
均只有 `rosdemo_ekf` 这一来源。模型节点仅发布轮关节变换，
底盘没有 `/tf` 发布端点。证据为 `tf_sources_1.log`、`tf_sources_2.log`。

## 连续启停与里程计一致性

所有真实运动均由操作者使用键盘完成：

```bash
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  -p linear_speed_m_s:=0.04 -p angular_speed_rad_s:=0.38
```

`i` 前进、`,` 后退、`j/l` 左／右转、`k` 停车。各组之间保留静止间隔，
完成后退出键盘。首轮记录到前进、后退、左右转 4 组；
重启后补测两次明确分开的前进及一次后退，完整覆盖连续停车后再次启动。
按键重复前的短暂超时停车合并在同方向试次内，持续时间以实际指令为准，
没有把操作提示中的“约 2 秒”当作精确时长。

分析窗口：同方向首条非零指令前 0.25 秒至末条非零指令后 0.75 秒。
数据包括正式里程计、原始轮速、IMU、指令、关节反馈、TF 和逐时诊断。

| 阶段／动作 | 轮速路径 | 正式 `/odom` 路径 | 陀螺仪积分 | `/odom` 偏航变化 |
| --- | ---: | ---: | ---: | ---: |
| 首轮前进 | 0.136921 m | 0.136057 m | +0.2117° | +0.2357° |
| 首轮后退 | 0.109007 m | 0.108668 m | −0.6047° | −0.6349° |
| 首轮左转 | 0.008607 m | 0.008186 m | +36.4309° | +36.3987° |
| 首轮右转 | 0.007494 m | 0.006857 m | −42.9226° | −42.9203° |
| 重启后前进 1 | 0.154887 m | 0.154158 m | +0.3607° | +0.3612° |
| 重启后前进 2 | 0.144317 m | 0.143941 m | +0.3300° | +0.3100° |
| 重启后后退 | 0.176584 m | 0.176217 m | −0.5140° | −0.5326° |

每组停车后均确认 IDLE、请求速度为零、四轮反馈为零。
从首条零速度命令到首次四轮零反馈约 0.296～0.387 秒；
停车 0.5 秒后的静止窗口，四轮反馈均保持为零。
这是经过下位机速度滤波后的反馈时间，不等同于测得的机械制动时间。

位姿一致性：首轮 7503 对、重启后 5760 对相同时间戳的 `/odom` 与里程计 TF，
最大位置差 0 m、最大偏航差 0°。未匹配的首尾消息不计入一致性结论。
分析结果为 `continuous_analysis.json`、`post_restart_analysis.json`；
可使用以下命令对已完成的原始记录重新分析：

```bash
python3 ~/rosdemo_jetson_ws/tools/analyze_localization_motion.py \
  ~/rosdemo_jetson_ws/logs/localization/authoritative_2026-10-12/post_restart_motion.jsonl \
  --output ~/rosdemo_jetson_ws/logs/localization/authoritative_2026-10-12/post_restart_analysis.json
```

上述结果验证融合与输入、TF 的一致性；距离没有外部测量真值，
不是新的轮径／轮距标定，也不是导航定位精度验收。

## 重启过程和最终状态

首轮结束后确认键盘退出、底盘 IDLE、四轮零速，再用 SIGINT 停止正式 launch。
日志显示底盘退出时发送 STOP，模型、底盘和 EKF 均正常退出。
`restart_gap.json` 确认 `/cmd_vel`、`/odom`、`/wheel/odometry` 均无发布者，
串口无占用，再使用同一正式启动命令重启。

第二次启动日志显示重新握手、发送 STOP、清除旧命令，
只有收到新指令后才允许运动。无指令观察 20 秒：
没有 `/cmd_vel` 消息和发布者，400 条轮反馈全为零，
校准保持有效（IMU `0x37`），原始轮速约 20 Hz、正式里程计及 TF 约 50 Hz。
随后完成两次前进和一次后退，操作者确认每次能启动、方向正常、停车正常。

最终状态（以 `ownership_final.json`、`final_host_state.json` 为准）：

- 手动 launch PID `6403`，底盘 PID `6460`，正式 EKF PID `6462`。
- 串口仅由底盘 PID `6460` 占用。
- `/odom` 与里程计 TF 的唯一所有者为正式 EKF；没有影子输出。
- 键盘已退出，无 `/cmd_vel` 发布者；底盘 IDLE、状态 `0x0150`、四轮零速。
- 两个底盘 systemd 单元均 `LoadState=not-found`、`ActiveState=inactive`。
- 没有启动导航或开机自启，没有修改运动安全门限。

以上 PID 是本阶段验收结束时的历史快照。该 launch 已在后续整机重启准备中退出，
当前进程不能使用旧 PID 停止。后续启动和停止应先核对实际进程；
当前状态见重启与断电恢复记录。自己在终端手动启动时，使用 Ctrl-C 正常退出即可。

后续整机重启准备时已结束本次手动进程：单独向 launch PID 发 SIGINT 后，
launch 等待 5 秒升级为 SIGTERM，模型、底盘和 EKF 最终均 clean exit，
底盘发送 STOP、串口释放。该后续关闭日志也追加在 `launch_2.log` 中，
不属于前面运动和重启试次的运行故障；当前已无本次手动进程。
整机重启记录将复查正常终端 Ctrl-C 路径。

## 诊断与范围限制

四段真实记录中，连接、遥测、通信协议、底盘、IMU 和 EKF 诊断均保持 OK。
正常 ACTIVE 运动不再出现上一阶段发现的底盘诊断误报。
主机和 MCU CRC、溢出、丢弃、解析错误和时间戳倒退为零；
STATUS 查询响应的重复时间戳计数仍存在，不是 CRC 错误。
电源 WARN 仍表示 DC/DC 后的母线监测模式和电池 SOC 不可用，未据此判定欠压。

本次静止 60 秒偏航漂移约 0.41°；没有绝对航向观测，仍需长期和温度变化测试。
首轮记录出现最大 110 ms 的 IMU 时间戳间隔，EKF 诊断保持正常；
后续带实际 SLAM／导航负载的时延需单独验收。
ROS launch 重启会重新建立局部里程计状态，本次未验收重启前后位置连续性。
车辆断电校准保持、整机重启、地面尺度标定、开机自启和导航均属于后续阶段。
