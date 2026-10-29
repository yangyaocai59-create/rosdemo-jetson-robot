# Jetson 整机重启与车辆断电恢复验收

本记录对应当时的融合配置。后续 10 分钟检查发现侧向约束遗漏并修正；
此处的电源恢复、校准标志、所有权和启停证据保留，
新的配置与稳定性检查见
[10 分钟稳定性记录](JETSON_STABILITY_10MIN_2026-10-12.md)。

状态：**验收通过：一次 Jetson 整机重启、一次车辆完全断电恢复**。
两轮实车运动均由操作者确认启动、方向和停车正常；最终保持正式模式手动运行，
键盘已退出，小车 IDLE、四轮零速。
上一阶段仅完成正式 ROS launch 重启，本阶段分别验证 Jetson 整机重启与车辆完全断电。
保持手动启动，不配置开机自启和导航，不修改或烧录 STM32 固件。

证据目录：工作区 `logs/localization/reboot_2026-10-12/`。

## 第一项：Jetson 整机重启

1. 保存重启前的主机 boot ID、运行时间、实际串口标识、ROS 所有权、
   静止轮速和 IMU 校准状态。
2. 正常停止正式 launch，确认底盘、EKF 退出，串口释放、小车静止。
3. 操作者在 Jetson 本机终端执行 `sudo reboot`，等待启动完成并重新连接。
4. 启动任何 ROS 节点前先读取新的 boot ID、运行时间、串口和 ROS 图，
   验证整机确已重启；由于没有自启服务，此时不应已有底盘或正式 EKF。
5. 只手动启动一次正式 launch，确认单一 `/odom`、单一里程计 TF 和校准门控。
   先观察实际 IMU 状态，再决定是否需要静止校准，不在取证前自动校准。
6. 检查静止漂移，再由操作者做低速前进和后退各一次，每项后停车，
   确认新指令启动和停车。

正式模式手动启动命令：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=1
ros2 launch --noninteractive rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

设备路径须与重启后的实际检查一致。旧手动 launch 的 PID 不可用于新进程。
远程启动使用 `--noninteractive`，使 launch 在收到父进程 SIGINT 时明确向子进程转发。
已核对本机 Humble 的 CLI 和 `launch/actions/execute_local.py`：
关闭事件使用 `send_sigint=not due_to_sigint or context.noninteractive`。
交互终端正常 Ctrl-C 的情形与单独给父进程发信号不同，不能混为同一关闭路径。

## 第二项：车辆完全断电恢复

第一项验收完成后再安排。先停车并停止 ROS，正常关闭 Jetson，
由操作者切断车辆电源及仍会给 STM32 供电的 USB 等连接，确认真正断电。
恢复供电和连接后，先读取 IMU 有效零偏标志及 MCU 启动时间，
再决定是否校准；不能把重新校准后的成功当作断电保存成功。
恢复后再次确认 ROS 所有权、门控和低速启停。

## 实测结果

重启前已保存：

- boot ID `855ab606-c1c3-4bde-8490-7426c7ddae27`，主机运行约 2721 秒。
- `/odom` 和原始轮速所有权检查正常；无速度指令发布者。
- 8 秒观察中四轮反馈为零，底盘 IDLE、请求速度为零，IMU 零偏有效。
- 向正式手动 launch 发 SIGINT 后，子节点未在 5 秒内退出，launch 升级为 SIGTERM；
  三个子节点最终均 clean exit，底盘退出时发送 STOP。
  该关闭时的信号行为已记录，后续需复查正常终端 Ctrl-C 的关闭路径。
- `/cmd_vel`、`/odom`、`/wheel/odometry`、影子输出均无发布者，串口已释放。
- 证据为 `before_host.json`、`before_ownership.json`、
  `before_stationary.json`、`stopped_before_reboot.json`。

以下为本次实际完成的两项结果，各自附独立日志。
断电恢复结论使用本次冷启动证据，没有将上一阶段的 `0x37` 当作本次恢复结果。

### Jetson 重启后的初始检查

- 操作者确认执行整机重启并恢复连接。
- 新 boot ID `97d7d4ca-14b9-4926-b748-f76960203e54`，与重启前不同；
  首次检查运行约 348 秒。
- STM32 USB by-id 路径不变；无底盘、EKF、速度发布者自动启动，两个服务仍未安装。
- 手动启动一次正式 launch，所有权检查 `ownership_ok=true`，
  实际里程计 TF 来源只有 `rosdemo_ekf`。
- 取证前没有重新校准。初始 8 秒四轮零速、无指令、诊断正常；
  IMU 为 `0x37`，零偏有效。
- MCU 时间持续增加、轮编码器计数保留，说明此次 Jetson 重启没有让 STM32 断电。
  不能据此认定车辆完全断电后的零偏保持已经通过。
- 证据：`after_host_before_ros.json`、`after_reboot_launch.log`、
  `after_reboot_ownership.json`、`after_reboot_initial.json`、`after_reboot_tf_sources.log`。

### Jetson 整机重启验收结果：通过

- 没有重新校准。60 秒静止：轮速约 19.9999 Hz、IMU 99.9842 Hz、
  正式里程计 49.9999 Hz、里程计 TF 50.0010 Hz；位置变化 0 m，
  融合偏航变化 −0.0514°，诊断正常。
- 操作者完成前进和后退各一次，确认启动、方向和停车正常，并退出键盘。
- 前进：轮速路径 0.091990 m、融合路径 0.091545 m；
  后退：轮速路径 0.080601 m、融合路径 0.079982 m。
- 每项停车后 IDLE、四轮零速；首次零轮速反馈分别约在零指令后 0.349 s、0.345 s。
- 5443 对同时间戳正式里程计和 TF 位姿完全一致。
- 整机重启后所有权和校准门控保持正常，无自动启动服务。
- 采用 `--noninteractive` 后，向父 launch 发 SIGINT 即明确转发到全部子节点，
  约 0.402 s 内子节点全部退出，底盘发送 STOP，串口释放，没有升级 SIGTERM。
- 证据：`after_reboot_stationary.json`、`after_reboot_motion.jsonl`、
  `after_reboot_motion_analysis.json`、`before_poweroff_ownership.json`、
  `stopped_before_poweroff.json`；`jetson_reboot_summary.json` 为 `passed=true`。

车辆断电前保存的 MCU 时间约 3,814,596 ms，编码器计数 `[1318,1265,1160,987]`、
IMU 标志 `0x37`，见 `before_poweroff_host.json`。
在车辆断电前，底盘和 EKF 已停止，随后由操作者正常关闭 Jetson 并切断车辆及 USB 供电。

### 车辆完全断电后的初始检查

- 操作者确认车辆和 STM32 完全断电再上电，并恢复连接。
- 新 boot ID `67dc801c-6c3f-413a-906c-36de07a3f321`，与断电前不同；
  首次读取时主机运行约 248 秒。
- USB by-id 标识不变，没有底盘、EKF 或速度指令自动启动。
- 手动启动一次正式 launch；MCU 首条 STATUS 时间 409,370 ms，
  显著低于断电前 3,814,596 ms，编码器计数为 `[0,0,0,0]`。
- 没有调用校准服务，IMU 首条标志即为 `0x07`，初始观察期间保持不变；
  固件上报已有有效零偏，校准门控按实际有效状态就绪。
- 单一 `/odom` 与里程计 TF 检查通过；先记录冷启动静止数据，再安排低速启停。
- 证据：`after_poweron_host_before_ros.json`、`cold_start_mcu_evidence.json`、
  `after_poweron_launch.log`、`after_poweron_initial.json`、
  `after_poweron_ownership.json`、`after_poweron_tf_sources.log`。

### 冷启动静止检查

没有重新校准，IMU 始终上报 `0x07`，有效零偏已就绪。
60 秒记录中，轮速 20.0003 Hz、IMU 100.0009 Hz、正式里程计 50.0002 Hz、
里程计 TF 50.0006 Hz；位置变化为 0 m。
原始陀螺仪积分 +0.7417°，正式里程计偏航变化 +0.7394°。
连接、遥测、协议、底盘、IMU、EKF 诊断均为 OK，电源监测模式保持已知 WARN。
`0x07` 没有本次校准结果位，表示启动时已有有效零偏；不是本次显式校准失败。
该残余偏航变化仍需后续长期、温度和负载测试，不由单次冷启动静止检查推断长期精度。
证据：`after_poweron_stationary.json`、配套原始 JSONL。

### 车辆完全断电恢复验收结果：通过

冷启动后不重新校准，操作者完成前进、后退各一次，确认能启动、方向和停车正常，
然后退出键盘。分析窗口与先前正式验收一致，包含启动和停车反馈。

| 动作 | 原始轮速路径 | 正式里程计路径 | 首次四轮零反馈延迟 | 停车后状态 |
| --- | ---: | ---: | ---: | --- |
| 前进 | 0.102004 m | 0.102018 m | 0.349 s | IDLE、零请求、四轮零速 |
| 后退 | 0.108385 m | 0.108338 m | 0.350 s | IDLE、零请求、四轮零速 |

延迟从首条零速度消息计到首次四轮零速反馈，包含下位机速度滤波，
不等于外部测得的机械制动时间。每项停车 0.5 秒后的静止窗口都保持四轮零速。

7492 对同时间戳 `/odom` 与 `odom → base_footprint` TF 位姿一致，
最大位置差 0 m、最大偏航差 0°。前后两阶段 TF 来源检查均只有正式 EKF。
连接、遥测、协议、底盘、IMU 和 EKF 诊断正常，现有安全门控未修改。
没有重新校准、没有修改或烧录固件；此结论对应当前固件的一轮完整断电实测。

证据：`after_poweron_motion.json`、原始 JSONL、`after_poweron_motion_analysis.json`、
`final_ownership.json`、`final_host_state.json`。
`reboot_powerloss_acceptance_summary.json` 的 27 项汇总检查全部通过，`passed=true`。

## 最终运行与后续安排

最终快照中，手动正式 launch PID 为 `4065`，底盘 PID `4119`、EKF PID `4121`。
STM32 串口仅由底盘占用；`/odom` 唯一发布者为 `rosdemo_ekf`，
原始轮速在 `/wheel/odometry`，底盘 `publish_tf=false`、校准门控为 true。
没有影子输出或键盘指令发布者，底盘 IDLE、状态 `0x0150`、IMU `0x07`。
两个底盘 systemd 单元仍未安装，未启动雷达、SLAM 或导航。

运行进程以本次 `final_host_state.json` 和 `manual_launch.pid` 为快照；
需要停止当前这份运行时，核对实际进程后向其 launch 发 SIGINT：

```bash
ps -C rosdemo_base_driver,ekf_node -o pid,ppid,comm,args
kill -INT 4065
```

`4065` 是本次当前运行的 PID，之后重启不得复用旧 PID。
本次使用 `--noninteractive`，已在同一阶段验证 SIGINT 转发及正常退出。

下一阶段仍是持续运行与地面标定，完成后再迁移 RPLIDAR C1M1-R2（USB）。
本阶段只验证启动恢复和短时运动，没有进行 30 分钟持续运行、外部距离真值标定，
也没有配置开机自启或导航。

冷启动运动采集中的接收频率约为轮速 20.002 Hz、IMU 99.845 Hz、
正式里程计 49.967 Hz；收到的 IMU 消息时间戳出现最大 110 ms 间隔，
EKF 诊断保持正常。该采集使用 SensorDataQoS，接收队列可能影响记录完整性，
目前不能据此判定 MCU 漏采。下一阶段应分别检查发布链路、接收队列和负载时延。
两次 60 秒静止偏航变化分别为 −0.0514° 和 +0.7394°，
有效零偏恢复并不保证偏航长期零漂移，温度变化和持续运行仍需验证。
