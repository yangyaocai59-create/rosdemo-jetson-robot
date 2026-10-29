# 搬动车辆后重载静止定位：2026-10-24

状态：Jetson 静止定位检查完成；用户确认 PC 地图/激光重合、模型位置及朝向正确。搬动后静止重定位通过；尚未进行今天的行驶或探索验收。

用户确认小车已被搬动，当前接近昨日起点与原朝向，设备已连接、遥控退出。未使用昨日终点位姿。

地图 `/home/jetson/rosdemo_maps/auto_explore_end_20261023` 的四个文件及昨日检查点全部 16 项 SHA256 匹配。源地图未覆盖；旧 active 定位检查点未更新。初始猜测 `[0,0,0]` 不是外部测量值。

## 执行与配置

新增可选定位配置入口与静止 bringup；仅本机编译 rosdemo_mapping，构建成功。具体命令见证据目录 start.sh、build_final.log。加载保存位姿图后启动单一底盘/EKF/模型与雷达。仅定位模式，不增加全局地图，不运行 Nav2 或探索。

参数见 localization.yaml：restamp_tf=true，transform_timeout=0.2，minimum_time_interval=0.5，minimum_travel_distance=0；仍使用工作空间 SLAM runtime patch v1。初始猜测的局部激光匹配不保证全局唯一定位，RViz 对照仍必要。

底盘速度订阅隔离到 `/relocalization/cmd_vel_disabled`，该话题无发布者，`/cmd_vel` 无发布者。原底盘安全门控保留，未清故障、未校准、未修改或烧录固件，没有发送运动指令。正常偏置恢复 gyro_bias_valid=true、calibration_result_valid=false 被接受。

## 约 35 秒静止观察

- /scan 10.014 Hz；/imu/data_raw 源频率 100.009 Hz；/wheel/odometry 20.000 Hz；/odom 50.032 Hz。
- 轮式线/角速度均为 0，轮式位置无变化；EKF 静止航向累计变化约 0.080°。这是短窗口观测，不是长期漂移验收。
- 293 次 map→laser TF 查询成功，失败 0。
- 激光匹配末位姿约 (0.7187 m, 0.2028 m, 2.379°)，35 秒内位置首末差约 1.8 mm；属于估计稳定性，不是测量精度。
- 地图 219×310 格，分辨率 0.05 m，已知 50252 格，与昨日保存状态一致。
- /odom 唯一发布者 rosdemo_ekf；/wheel/odometry 为 rosdemo_base_driver；/scan 为 c1_supervisor；/map 为 slam_toolbox。10 秒逐发布端 TF 观察：map→odom 仅 slam_toolbox 一个端点实际发布（160 条）；odom→base_footprint 仅 rosdemo_ekf（437 条）。SLAM 的另一个 TF 端点未发变换，不能按话题端点数误判重复 TF。见 tf_sources.txt。
- IDLE、运行/控制故障 NONE；CRC、版本、长度、回退时间戳和丢帧计数为 0；汇总跨消息时间戳重复计数 71，未据此声称所有时间戳唯一。
- 电机母线约 11.3 V；现有诊断仅监测母线，不提供剩余电量。

## PC 确认及后续

PC 配置 `src/rosdemo_mapping/rviz/relocalization_remote.rviz` 仅显示地图、模型、TF、激光，支持 /initialpose；不含导航目标按钮。用户反馈“重合，正确”；未使用 2D Pose Estimate，未恢复运动。若墙面不符，保持静止，在已知地图位置提供朝向后再进行初始位姿调整。

对齐确认后才记录新停车估计，并讨论恢复续建图；此静止定位运行的底盘输入隔离，不能直接打开遥控行驶。未通过今天的运动定位验收，也未启动今天的自动探索。

本机 VSCode 文件索引持续占用多核：仅对已核对的索引 rg 线程暂设 CPU5，原 CPU affinity 及命令记录在 ide_index_affinity.json。机器人进程不受该限制；非永久设置。

Wi-Fi 禁用省电配置在今日重启后实测仍为 off、连接属性 disable，无需手动重复执行。

证据：`logs/exploration/relocalization_20261024/`，包含 start.sh、配置、构建日志、launch.log、static.jsonl、static_summary.json、tf_sources.txt、检查点校验与运行 PID。

## 静止确认后的续建准备

已按正常 SIGINT 退出静止定位栈（PID4155），保存当前地图估计位姿 [0.718118177482762, 0.20185414646550445, 0.04265082964293889]（yaw rad，约 2.444°）。基于昨日配置另存 mapper_resume_current_pose.yaml，仅替换 map_start_pose，不修改昨日冻结检查点。

随后启动 enable_motion=false 的完整续建预览，探索保持暂停，max_run_s=180；不调用启用探索服务。新 PID 与命令见 preview_process.json/start_preview.sh；检查结果见 preview_preflight.json。地图源仍为昨日四文件，没有重新创建空图。此时 Nav2 预览已启动，但真实速度出口隔离。
