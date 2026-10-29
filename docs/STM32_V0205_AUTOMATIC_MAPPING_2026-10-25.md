# STM32 0.20.5 自动续建观察（2026-10-25）

本轮五分钟连续运行**未通过**：启用后75.231秒，STM32主动上报`HEALTH_MANAGER(5)`，ROS取消目标并停车。传入任务记录含准备及收尾约78秒，不将其当连续运动时间。已保存新图、停车位姿和故障证据；没有自动解锁、复跑、重新校准、修改或烧录固件。摄像头继续暂缓。

## 环境与范围

Jetson Orin Nano Super 8GB、Ubuntu22.04、ROS2 Humble；robot_localization3.5.4、Nav2 1.1.20；SLAM Toolbox2.6.10加本机补丁v4（上游8293d21fe5c816d0405e0cc1f3eb46c70659c267）。快照、1秒重绘请求、2线程、publish_graph=false、闭环开启，原UDP-only传输。版本包完整后缀可用`dpkg-query -W`核对。STM32版本0.20.5由工程师交付说明确认，参考源码提交4650556e8c224d456e0f2a65c367cb2545388cf3；本次未打开调试UART查询运行横幅，不宣称另做过固件版本读取。

ROS驱动、RAW v2一次偏置换算、轮径65mm、1560counts/rev、有效轮距0.395m、EKF输入、TF及安全阈值均未修改。`/odom`仅EKF发布，底盘`/wheel/odometry`保留；底盘实际`/cmd_vel`仅scan_cmd_vel_guard发布。线速和角速指令峰值分别0.15m/s、0.40rad/s。PC只运行RViz，遥控退出，现场人员看护。

这是原6×6m内已知路线的自动行驶续建观察，不是全图前沿覆盖，也不是外部尺寸/角度精度验收。

## 重定位与独立驶入

先由旧检查点及手动运行的局部里程估算初值；用户反馈显示不对齐，因此该初值明确作废。用户用PC的2D Pose Estimate重新设置后确认地图、激光及车头方向对齐，再进行路径检查与驶入；没有把旧停车位姿当当前位置。

独立驶入目标(1.7,3.0,0)，规划2.962m、静态净距至少0.65m。监督器启用30.133秒，目标成功，轮式估计3.042m，抵达估计位置误差0.0508m，最终四轮/命令为零、底盘无故障。用户确认运动正常、无碰撞、已停车、RViz对齐。此段通过，单独记录于`entry/`。

驶入图保存为`/home/jetson/rosdemo_maps/central_v0205_entry_20261025`。首次SerializePoseGraph成功，SaveMap返回255，日志为地图订阅2秒超时；保留失败事务。随后独立map_saver_cli使用8秒订阅等待成功。只改变保存进程的等待时间，没有修改运动/传感器门控；未把原失败结果改写为成功。恢复检查点`robot_20261025_192922_061052`经哈希校验，用于下一段启动。

## 五分钟候选：提前暂停

map范围x=[0,6]、y=[2,8]m。起始停车估计(1.6673,2.9692,0.0185rad)。首个斜向连接净距0.55m低于既定0.60m检查标准，未发送运动，保存拒绝记录；将同一循环的起始顺序调整为D→E，保持原边界、目标集、净距标准及所有运行门控。连接段1.860m，循环约13.612m，E(3.5,3.0)→A(3.5,7.4)→B(0.7,7.4)→C(1.7,4.8)→D(1.7,3.0)→E。六段只规划检查均通过。

| 项目 | 本次记录 |
|---|---|
| 计划上限 | 300秒 |
| 启用至健康故障暂停 | 75.231秒 |
| 完成途经点 | 2；第3个目标被取消 |
| 轮式估计路程 | 9.068m |
| 匹配位姿越界 | 0 |
| 地图接收 | 67张 |
| 地图接收时源龄最大值 | 1.527秒 |
| 相邻接收前持有源龄最大值 | 3.318秒，未触发原6秒门控 |
| 地图最大接收间隔 | 2.072秒 |
| 最终命令/四轮速度 | 全部为0 |
| 现场确认 | 已停车、无碰撞、地图与激光对齐 |

路程、匹配位姿及目标误差均是机器人估计，不能当作外部实测真值。

## 故障事实与分析边界

首条故障：MCU时间4001488ms，`state=FAULT(3) fault=HEALTH_MANAGER(5) controller_fault=NONE(0) stop=FAULT(6) flags=0x01D0`，请求速度已被下位机置零。之后ROS监督器以`Base fault: HEALTH_MANAGER`暂停，Nav2取消；客户端收到action状态5是取消结果，不是独立故障。收尾记录中的`Paused by operator`来自客户端清理，不取代原始健康故障原因。

故障前同一窗口USB收发持续，host CRC/version/length/rejected_ack及MCU CRC/rx_overflow/tx_drop均为0；IMU READY、bias有效且未在校准，没有IMU读错误。没有地图超时或现场碰撞反馈。

右侧两轮在故障前出现持续低反馈。例如前1.0秒，主机命令约vx=0.040m/s、wz=-0.183rad/s，LF/LR/RF/RR反馈529/507/0/0cps。按现有几何作纯运动学计算，左右目标约582/29cps；**这只是由主机指令计算的估计，不是导出的实际MCU控制器目标/PWM**。在这种前进带右转的组合指令下，内侧轮目标很低，值得核对持续低反馈保护。

参考提交的`FaultManager`可因关键任务心跳、系统初始化或轮子反馈保护锁止；USB STATUS仅上报总类HEALTH_MANAGER，并不包含`latched_faults`、任务掩码或轮掩码。因此“内侧低速反馈触发保护”只是候选，不能据此确认卡轮、误报、任务超时或新转向修正的缺陷。现有证据不足以认定是IMU、ROS换算或0.20.5引入的回归；需要下位机保留的子故障记录。

旧0.19.1同区域v4记录为300.061秒、12个途经点、无底盘故障。此次路线起始顺序、地图、起点及运行条件不同，只能作为历史对照，不能作为受控A/B归因。0.20.5先前纯左右转、直线手动回归及本次独立驶入通过，也不代表所有组合速度都已验收。

## 保存与当前状态

新地图前缀：`/home/jetson/rosdemo_maps/central_v0205_observation_20261025`；yaml、pgm、posegraph、data四文件齐全。图序列化result=0，地图使用独立map_saver_cli、transient-local、8秒订阅等待保存成功。没有调用失败的SaveMap后伪造成功值。

检查点：`/home/jetson/rosdemo_checkpoints/robot_20261025_193848_315034`，latest指针已更新，保存配置/地图/关键代码及二进制哈希并校验。停车估计(0.735118,7.285282,2.286698rad)，只在车体未移动时可作为恢复初值；检查点明确acceptance_passed=false。保存成功不等于本次300秒运行通过，也不等于新图独立重载定位验收通过；新图本轮未再重载。

保存后正常SIGINT退出机器人栈，硬件驱动、EKF、SLAM及Nav2已退出；未发送清故障、校准或新的行驶目标，未配置自启。旧版本地图与报告均保留。

## 命令与证据

Jetson实际启动入口（逐段执行，避免重复驱动）：

```bash
bash tools/robot.sh launch mapping --real --checkpoint /home/jetson/rosdemo_checkpoints/robot_20261025_192922_061052 --same-pose --route logs/navigation/v0205_auto_mapping_20261025_190831/patrol/route.json
/usr/bin/python3 logs/navigation/v0205_auto_mapping_20261025_190831/patrol/run_trial.py
```

以上为本次历史执行命令，**当前有健康锁止，不能照抄直接恢复运动**。运行前环境由ROS/工作空间setup、域0、LOCALHOST_ONLY=0和原fastdds_udp.xml统一配置，完整实参在process.json。第二个程序只发送NavigateToPose和心跳，不直接发布速度。保存脚本`save_observation.py`先请求暂停并验证四轮零速，再序列化、保存地图和freeze检查点。

证据根目录：`logs/navigation/v0205_auto_mapping_20261025_190831/`。关键文件：`context.json`、`test_plan.json`、`entry/metrics.json`、`patrol/preflight.json`、`patrol/route.json`、`patrol/trial.json[l]`、`patrol/metrics.json`、`patrol/fault_analysis.json`、`patrol/fault_excerpt.log`、`patrol/fault_window.jsonl`、`patrol/fault_window_quarter_second.csv`、`patrol/rosbag/`、`final_save/saved_state.json`、`final_save/checkpoint_result.json`、`runtime_stopped.json`。原始STATUS/WHEEL/RAW v2采样日志在frontend.log及fault_raw_excerpt.log；传感器ROS消息保存在bag，不把1Hz终端RAW摘要说成完整100Hz原始USB抓包。

下一步：先向下位机核对当前健康故障的latched_faults、critical_stale_task_mask、latched_stalled_wheel_mask和故障前实际轮目标/反馈/PWM。不要为赶满5分钟自动清锁、放宽保护、改轮距或额外补偿IMU。调试串口历史上曾关联PIN RESET，本轮未打开，避免丢失现场记录。确认子原因后只做针对性的最小回归，再决定是否重复300秒。
