# 手动建图与重载定位分阶段验收

日期：2026-10-16，Asia/Shanghai。仅手动驾驶、建图与定位；不启动自主导航，
不更改底盘安全门控，不修改或烧录 STM32 固件，不强制重新校准 IMU。

## 结论状态

**执行节奏更新：用户要求每阶段发现的问题先解决、在相同条件下复测验证后再推进。**
当前停留在阶段 2。一次获准的显式校准后，两段 60 s 静止复测达到 ≤1°/min 的目标；
但普通断电恢复后偏航率约 **+2.08°/min，超出同一目标，阶段 2 整体未通过**。
恢复状态 bias=1、cal_result=0 正常；未再次校准，阶段 3 不开始。
后续接入 CH340 已补齐新一次启动日志：最新记录 A/seq3、恢复 raw=[-57,25,158]，
校准温度 29.10℃，14 对 RAW/SI 算术核对一致，支持该次保存、恢复与应用正常。
这次读取附近出现新的 PIN RESET，用户未操作复位；须与前次 60 s 失败窗口分开记录。
数据在 `uart_connection_165426/`，暂不反复开关 UART。静止残差未因补齐日志而转为通过。
修复前原始 IMU/odom -6.740°/90 s 的基线保留；静止地图筛查本身只证明 SLAM 可以补偿航向。
阶段 3 的记录准备已取消，未要求用户开始一圈路线。下面路线和重载说明仅作后续方案。
不因定位专用入口已编译而启动该阶段，不强制校准、改门控或烧录固件。
现有静止样本复核见 `static_bias_review.json`：三个 30 s 窗口残余偏航率约
-4.34/-4.53/-4.62°/min，温度约 28.434–28.533℃；整个窗口 bias_valid=true、
calibration_active=false、calibration_result_valid=false，属于正常恢复状态。
小温度变化不足以据此证明温漂因果。ROS 解码只乘单位系数，gyro 积分与 EKF yaw
一致；未发现二次扣偏或 EKF 额外放大这一现象。残余传感器偏置来源尚未定位。

本项进一步只读核对见 `static_bias_layer_review.json`：较晚静止窗口 5500 样本，
gz 均值 -0.00146164 rad/s，约 -5.025°/min，温度约 28.758–28.838℃。
这些记录中热稳定等待没有消除残差，不能把等预热直接记成修复。
冻结交付实现确认只有一次静态 bias、无温度补偿；本机没有读取当前 Flash 的 raw bias，
不能把交接日志的验收数值当作今天实际保存值。
当前核对没有重新独占 USB 抓当前原始字节，协议一致性还参考了 10 月 14 日已通过的
2665 帧同字节 native/Python 比较；严格区分历史验证与今天 ROS 观察。

提出但尚未执行：经用户明确同意后，在本体静止且键盘退出时，仅调用一次
`/rosdemo_base_driver/calibrate_imu`（std_srvs/srv/Trigger），约 5 s，
随后先测 60 s 残余偏航，改善后再做第二个 60 s 窗口确认。
本轮暂定工程筛查目标为 |残余偏航率|≤1°/min，不是厂商指标，也不要求每个样本为零。
现有固件可能将新偏置追加保存到 Flash，所以本项等待明确许可，不因 bias_valid=1 自动执行。
USB 成功/flags 仅能确认当前 RAM 校准结果，不能独立证明本次 Flash 持久化已通过。

用户随后明确同意上述一次校准及静止复测，并确认键盘退出、本体静止。
批准记录 `imu_calibration_once_approval.json`。本轮脚本
`tools/imu_stationary_calibration_trial.py --out <本轮>/imu_calibration_once --execute-once`
先观察 10 s 当前基线，再仅调用一次 Trigger；不自动重试，第一段 60 s 达标才继续第二段。
一次性输出目录拒绝覆盖，调用前写入次数标记，异常不会静默重复执行。
逐条样本在 `imu_calibration_once/samples.jsonl`，阶段结果在 `result.json`，
输出日志 `imu_calibration_once.log`，本轮已执行完成，最终结果如下。

| 当前条件下的样本 | 融合 odom 偏航率 °/min | IMU 积分偏航率 °/min | 结论 |
| --- | ---: | ---: | --- |
| 紧邻校准前 10 s | -5.41909 | -5.40414 | 原残差超出本轮目标 |
| 校准后第一段约 60 s | +0.05520 | +0.05446 | 通过 |
| 校准后第二段约 60 s | +0.00280 | +0.00421 | 通过 |

只调用一次服务，回复 success=true；恢复 READY/flags0x37，bias、cal_result、cal_success 有效。
两段各收到约 6000 条 IMU，100 Hz，源最大间隔 11 ms、无非递增；
四轮速度为零、关节位置不变、odom 位置不变、无底盘故障、无速度发布/运动指令。
温度约 29.105–29.201℃。结论为“当前工作条件下重新估计零偏显著降低了残差”，
不据此断言原残差全部来自温度，也不宣称不同温度或新启动同样通过。
未改固件、ROS 解码/融合生产参数或安全门控，未再次扣偏。
`imu_calibration_once/comparison.json` 保留前后比较及适用范围。

下一项仍属于阶段 2 的普通断电恢复只读检查现已完成。
用户确认 STM32 完全断电上电；MCU uptime 新启动已观测。
ROS 仅重启唯一底盘/模型/EKF，静止 SLAM 保持停止，雷达保持原进程。
重启后 flags0x07、无校准操作、无错误；但 IMU 积分约 +2.07491°/min、
odom 约 +2.08244°/min，60 s 内六段残差持续约 +1.95～+2.18°/min。
新启动温度约 29.306–29.357℃，本次没有验证全温区稳定性。
恢复状态通过、残差目标未通过；USB 不暴露 raw bias/seq，不能据此断定最新记录是否写入/选中。
记录 `imu_power_restore/analysis.json`；最小下位机只读资料请求见
`STM32_IMU_RESTART_RESIDUAL_HANDOFF_2026-10-16.md`。
不再次自动校准、不放宽指标、不修改/烧录固件、不开始手动路线或自主导航。

| 独立结论 | 当前状态 |
| --- | --- |
| 建图通过 | 待验收，不能凭地图已生成判定 |
| 重载定位通过 | 待验收，不能用恢复建图替代定位模式验收 |
| Nav2 自主导航 | 未开始，须在上述工作完成后另行验收 |

当前运行原始记录目录：
`logs/acceptance/manual_slam_2026-10-16_161259/`。
`logs/acceptance/current_run.json` 指向本轮；
`logs/mapping/current_processes.json` 记录真实进程 PID、命令与本次 boot_id。
昨天索引仅作历史快照，今天重启后旧 PID 无效。

## 本轮配置与证据

Jetson ARM64，Ubuntu 22.04.5、ROS 2 Humble，L4T 36.4.3。
实装 SLAM Toolbox 2.6.10、robot_localization 3.5.4、Fast DDS 2.6.12、
rmw_fastrtps_cpp 6.2.10、rosbag2 0.15.17。完整 Debian 包版本写入 `software_versions.txt`。
域 0、ROS_LOCALHOST_ONLY=0、rmw_fastrtps_cpp。
Jetson 使用 `tools/network/fastdds_wifi_jetson.xml`，限定 192.168.43.3 与回环，保留同机 SHM。
PC 192.168.43.2；RViz 只在 PC 运行。

配置原件快照及 SHA256 在 `config_snapshot/` 与 `manifest.json`，
另保留网络、路由、无线省电、内核信息及精确启动命令。
本轮开始实查 Wi-Fi 省电为 on，未自动修改。昨天无线交付间断和负载顿挫均未消项。
电机母线电压仅为监测值，不能当作电池电量或未经验证的欠压结论。

固定 TF 配置，单位 m：

| 变换 | 平移 x,y,z | 旋转 |
| --- | --- | --- |
| base_footprint → base_link | 0, 0, 0.0325 | 0 |
| base_link → imu_link | 0, 0, 0.140 | 0 |
| imu_link → laser | 0.090, 0, 0.055 | yaw=π |
| base_footprint → laser（合成） | 0.090, 0, 0.2275 | yaw=π |

动态 TF：EKF 独占 odom → base_footprint；建图或定位 SLAM 节点独占 map → odom。
底盘仅发布 /wheel/odometry，EKF 独占 /odom，不重复启动底盘或两份 SLAM。
IMU 输出已由 MCU 扣零偏；ROS 只做协议单位转换，不再次扣偏，不硬编码验收偏置。
正常 Flash 恢复 bias=1、cal_result=0 不触发强制校准。

## 阶段、方法与初步工程判据

以下为本轮先行约定的工程筛查门槛，不代表测绘级精度或产品标准。
若场地不具备测量条件，对应项留“未验证”，不能以估计距离写成通过。

1. **输入与 TF**：核对双 USB by-id、读写权限、校准状态、唯一发布者、实装参数。
   检查 /scan 8–12 Hz、轮反馈约 20 Hz、IMU 约 100 Hz、/odom 约 50 Hz；
   记录实际值和最大间隔、源时间戳非递增、非有限数值及 frame_id。
   直接观察各 TF 边的源 GID；不能因为 /tf 有多个发布者就判断重复里程计 TF。
2. **静止**：用户确认落地、无人触碰、键盘退出。分别报告编码器、原始 IMU、
   odom 和 SLAM map 下的位移/航向；残余偏航不得被 SLAM 校正后的结果掩盖。
   地图静止观察约 60 s，初步要求 map 下位移不超过 0.05 m、航向峰峰值不超过 2°；
   原始 IMU/odom 漂移单列实测值和遗留问题，不宣称零漂消失。
   扫描源时间戳 TF 查询在预热后延后约 0.1 s 再查，报告成功/失败数，不重打时间戳。
3. **低速手动建图**：PC 图形遥控，先 0.06 m/s、0.20 rad/s，现场人控制；
   路线先记录再行驶。用户已确认可绕一圈回起点、有卷尺，场地尺寸尚待补充。
   标记起点 A 与朝向，依次记录 A→B→C→D→A 或实际路线；拐弯慢行，停车观察。
   记录指令间隔、轮速、供电与 STOP/故障；持续顿挫需另列问题，不能凭出图消项。
4. **闭环与尺寸核对**：同一车体固定点回到 A 的标记并对齐初始朝向；
   实际偏差与 SLAM 估计偏差分别记。初步地图估计闭环误差 ≤0.15 m、≤5°，
   并检查闭环前后墙面、图像有无错层/明显双墙。回起点不是单凭优化后端点重合。
   卷尺量至少两处不同方向、最好 ≥1 m 的墙间距离，并记录端点；
   地图在相同端点上量尺寸，误差 Lmap-Lreal、相对误差均记录，
   初步要求绝对误差 ≤max(0.10 m, 5%×Lreal)，考虑本轮 0.05 m 栅格分辨率。
5. **保存、重载定位**：停车退出键盘后另存新前缀 .yaml/.pgm/.posegraph/.data，
   核对非空、元数据及 SHA256，再停止建图节点。
   使用 SLAM Toolbox 的定位专用节点和已保存位姿图，不启动 Nav2 或 AMCL，
   不把同一 mapping 节点 deserialize 后继续建图算作“定位通过”。
   分别做已知起点重载、手动短路线与回点检查；提供初始位姿的方式如实记录，
   不宣称已经验证无初始位姿的全局重定位。位置/朝向初步门槛同闭环项；
   比较已保存栅格与定位发布地图，记录匹配质量和失锁，禁止用追加建图掩盖定位错误。
6. **持续运行**：默认在重载定位模式观察 10 min，期间记录 CPU/RSS、话题频率、
   TF 与定位有效性、USB/协议/底盘故障；安排少量现场手动运动，时段分开记录。
   中断、重启和改参数不能拼成一次连续通过。建图期间位姿图增长与定位模式内存
   分别记录；保存相关地图与日志，不覆盖已验收结果。

## 阶段实际进度

输入与 TF：本阶段通过。`runtime_inputs.json`、`input_tf.json`、`tf_sources.log` 为证据。
底盘 active；无 /cmd_vel 发布者；校准门控 true；driver publish_tf=false、EKF publish_tf=true。
雷达 /scan=10.003 Hz、源最大间隔 102.92 ms、时间戳无非递增；
接收时源时间戳年龄中位数 103.10 ms，frame=laser。非有限远距回波允许为 Inf，样例 NaN=0。
三条固定 TF 及合成位置与上表一致；实际 odom → base_footprint 只来自 EKF GID，
robot_state_publisher 的动态 TF 为四轮关节，不能误判为重复里程计。

静止原始输入：`static_localization.json` 与逐条 `static_localization.jsonl` 已保存。
90 秒 /odom 4500 条（约 50 Hz）、轮里程计 1800 条（20 Hz）、IMU 9000 条（100 Hz）。
轮速及位置变化均为零，轮里程计航向变化零；融合 /odom 航向变化 **-6.740°**。
IMU gz 平均 **-0.0013073 rad/s**，积分 **-6.740°**，与融合结果一致。
输出源时间戳没有非递增，源最大间隔 odom 30 ms、轮反馈 50 ms、IMU 11 ms；
观察器接收最大间隔约 153–160 ms，两类间隔不混写。
正常恢复 flags=0x07、gyro_bias_valid=true、calibration_result_valid=false，未调用校准服务。
静止轮速零不能证明 IMU 零漂消失，本项不能表述为“IMU 全部通过”。

静止地图筛查通过（带上述原始偏航遗留项）。`static_scene/analysis.json` 和
`static_map_scan_and_yaw.png` 为证据：60 s 采集窗口，剔除最初 5 s 缓存预热，
550/550 次原扫描时间戳 TF 查询成功；map 下最大位置偏移 0.00892 m、
航向峰峰值 0.321°，同段 odom 偏航约 -4.597°，SLAM 以 map → odom 进行修正。
最后一帧选定 0.1–5 m 回波到占用栅格中心距离中位数 0.02338 m、P90=0.03742 m，
只是同一雷达与地图的一致性，不是卷尺尺寸精度。原始 bag 已正常关闭。
缓存清空期间额外收到的两帧在规定 60 s 之外，单列排除；其中一帧尚未查询 TF，
不将其算作运行中 TF 失败，也没有把预热失败擦除。

阶段 3 的记录曾准备在 `manual_loop/`，随后按用户要求停止并保留，实际路线尚未开始；
用户仅确认可走一圈、有卷尺，实际路线、两处尺寸、闭环回点误差均未提供。
阶段 4–6 未完成；没有本轮地图尺寸误差或重载定位通过结论。

## 当前下一步的 PC 操作

Jetson 底盘、雷达和 SLAM 由代理各启动一份，PC 不重复启动任何机器人节点。
PC 桌面本地终端 1 可执行 `bash ~/rosdemo_rviz/start_rviz.sh` 观察；
本轮未接入导航，不要点击导航目标。
PC 桌面本地终端 2 执行：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE
/usr/bin/python3 ~/rosdemo_rviz/pc_keyboard_teleop.py \
  --ros-args -p linear_speed_m_s:=0.06 -p angular_speed_rad_s:=0.20
```

在地面标 A 点与初始车头朝向，记录车体同一固定点。操作一圈回 A 附近，
松键停车后别手推对齐，量前后/左右偏差，说明车头是否对齐，再 Esc 退出。
同时记录实际路线、至少两处墙间尺寸和对应墙面、顿挫/停车、RViz 墙面与激光表现。
明显连续顿挫或异常偏转时先松键/空格停车、退出反馈，不强行完成一圈。

## 重载定位入口准备情况

新增 `rosdemo_mapping localization.launch.py` 与 `config/localization.yaml`，
只使用官方 `localization_slam_toolbox_node`，mode=localization、use_sim_time=false，
必须提供存在的绝对位姿图前缀及有限初始 x/y/yaw。
本机 `colcon build --packages-select rosdemo_mapping --symlink-install` 通过；
独立 ROS 域 178 下验证参数可列出、缺失位姿图在节点启动前被拒绝。
准备不等同实车重载定位通过，当前仍运行 mapping 模式，未切换、未启动自主导航。

## 后续边界

上述手动建图、保存与重载定位工作完成并分别出结论后，下一阶段才是 Nav2：
实测车体 footprint、局部/全局代价地图、规划器、碰撞/传感器失效处理和低速自主控制验收。
本轮不通过点击 RViz 导航目标来替代手动路线，不启动自动探索。
