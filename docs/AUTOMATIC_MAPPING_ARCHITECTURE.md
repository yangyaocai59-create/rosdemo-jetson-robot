# 陌生房间模块的新入口

用户最新目标使用独立`rosdemo_auto_mapping`，默认整间房并支持矩形，见[设计说明](ROOM_AUTOMAPPING_DESIGN.md)、[交付命令](../src/rosdemo_auto_mapping/README.md)和[软件验证边界](ROOM_AUTOMAPPING_SOFTWARE_ACCEPTANCE_2026-10-25.md)。以下保留旧前沿/固定区域工具及历史验收，勿把旧区域300秒当作陌生房间完成验收。新模块不修改底盘、EKF、TF和原地图。

# 自动建图架构与固定操作入口

2026-10-25。目标是运行、暂停、保存、重载形成闭环，为后续摄像头接入留出接口。轮距和IMU精度优化不再作为本阶段接入条件；安全门控保持。当前命令上限直线0.15 m/s、角速度0.40 rad/s，临近障碍和目标时自动减速。

```mermaid
flowchart TD
  MCU[STM32 USB CDC] --> Base[rosdemo_base]
  Base --> Wheel[wheel/odometry]
  Base --> IMU[imu/data_raw]
  Wheel --> EKF[robot_localization EKF]
  IMU --> EKF
  EKF --> Odom[唯一 odom 与 odom 到 base_footprint TF]
  Lidar[RPLIDAR C1] --> Scan[scan]
  Scan --> SLAM[SLAM Toolbox]
  Odom --> SLAM
  SLAM --> Map[map 与 map 到 odom TF]
  Map --> Nav2[Nav2规划与控制]
  Goals[前沿探索 或 有限区域途经点] --> Nav2
  Supervisor[暂停、时限、输入时效、范围和底盘健康监督] --> Goals
  Nav2 --> Smooth[速度平滑]
  Smooth --> Collision[碰撞监控]
  Collision --> Guard[雷达时效速度门控]
  Guard --> Cmd[唯一实际 cmd_vel 出口]
  Cmd --> Base
  Map --> PC[PC RViz]
  Scan --> PC
  Camera[未来摄像头驱动] -.图像与内参.-> Vision[独立视觉模块]
```

前沿探索通过explore_lite选未知边界；区域途经点按显式路线和边界运行。二者只选择一个目标来源。区域巡行在mapping模式能继续更新地图，但不等于完整未知区域覆盖。固定地图localization模式只重定位，不生成新位姿图。

## Jetson终端：固定操作

新工具为 `~/rosdemo_jetson_ws/tools/robot.sh`，自动设置本机ROS环境。没有开机自启。现有底盘/建图栈必须先正常退出，不能重复启动。

查询与暂停可用于正在运行的本项目会话：

```bash
bash ~/rosdemo_jetson_ws/tools/robot.sh status
bash ~/rosdemo_jetson_ws/tools/robot.sh pause
```

全新前沿建图先预览；预览退出后才能启动真实输出。两种启动都保持暂停：

```bash
# Jetson终端A：无实际速度输出预览
bash ~/rosdemo_jetson_ws/tools/robot.sh launch mapping --seconds 300
# Ctrl+C退出预览后，终端A启动真实模式，仍暂停
bash ~/rosdemo_jetson_ws/tools/robot.sh launch mapping --real --seconds 300
# Jetson终端B：现场条件具备、PC显示确认后开始
bash ~/rosdemo_jetson_ws/tools/robot.sh start
```

本工具将每段限制在1–300秒；输入过期、底盘故障等仍会提前暂停。外部途经点会话必须由带心跳的有限任务客户端启动，`start`会拒绝，不能绕开客户端。

当前6×6米区域使用已规划路线JSON，启动时显式传`--route`，会启用外部途经点模式，保持前沿探索关闭；时限和边界来自路线文件。以下是区域模式，不能与上面的前沿模式同时启动。每次恢复都应先静止定位并检查当日路线，不应直接复用未知场地的路线：

```bash
# Jetson终端A：上一份launch已正常退出后，从最新检查点恢复，保持暂停
bash ~/rosdemo_jetson_ws/tools/robot.sh launch mapping --real --checkpoint latest --same-pose \
  --route ~/rosdemo_jetson_ws/src/rosdemo_exploration/config/central_6m_route.json
# Jetson终端B：静止定位、路径及现场条件确认后，开始这一段有限任务
bash ~/rosdemo_jetson_ws/tools/robot.sh run-route \
  ~/rosdemo_jetson_ws/src/rosdemo_exploration/config/central_6m_route.json --allow-motion
```

`run-route`只启动带心跳的目标客户端，不再启动底盘，不直接发布速度。输出目录为`logs/sessions/waypoints_时间/`。`launch`在`logs/sessions/launch_时间/`保存实际命令、mapper参数、路线及完整终端日志。实车验收的高频传感器数据另由rosbag录制，不能把普通运行日志当成完整原始数据包。

保存会先请求暂停并检查轮速为零，再保存栅格、位姿图、估计停车位姿、运行参数及文件校验值；拒绝覆盖已有地图。每次使用新名称：

```bash
bash ~/rosdemo_jetson_ws/tools/robot.sh save auto_20261025_session1
bash ~/rosdemo_jetson_ws/tools/robot.sh check latest
```

成功后生成 `~/rosdemo_checkpoints/robot_时间/`，并更新独立指针 `latest_robot_checkpoint.txt`。保存成功不代表建图或定位验收通过。源码或二进制有变化时校验会拒绝恢复，应核对变更后重新形成检查点，不能直接改哈希掩盖差异。

关机前保存成功，再Ctrl+C退出终端A。下次没有搬动车体时，先恢复静止定位：

```bash
bash ~/rosdemo_jetson_ws/tools/robot.sh launch localize --checkpoint latest --same-pose
```

确认PC地图/激光/朝向后，退出定位，再从同一检查点续建（仍暂停）：

```bash
bash ~/rosdemo_jetson_ws/tools/robot.sh launch mapping --real --seconds 300 --checkpoint latest --same-pose
```

车被搬动后禁止使用 `--same-pose`。已知大致地图位置时改用 `--initial-pose x y yaw`（米、弧度），保持静止并确认重定位，不能把估计值当外部真值。不能确定位置时先人工协助定位，不直接自动行驶。

## PC桌面本地终端：只显示

不是Jetson或SSH终端。首次复制配置，以后只执行source及之后的命令，关闭旧RViz只保留一份：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_exploration/rviz/exploration_remote.rviz ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/exploration_remote.rviz
```

## 当前验收边界

| 项目 | 2026-10-25当前状态 |
|---|---|
| 原建图、重载定位及实车启停 | 有既有验收记录，不能代替今日新配置长段验收 |
| 地图栅格快照与v4发布/渲染修正 | 本机编译、原运动门控和快照测试通过；真实4506帧图1/2/4线程与原栅格逐格一致，闭环保留 |
| 完整隔离定位回放 | 172.829秒通过，地图源龄最高4.826秒，6秒门控超限0 |
| 完整隔离建图回放 | v3完整198.256秒通过，地图源龄最高4.479秒，6秒门控超限0；GetMap一致 |
| 今日静止重定位 | PC确认地图、激光、位置和朝向正确 |
| 今日新配置驶入 | 约30秒抵达、指令/四轮归零，用户确认运动/停车/显示正常；单次驶入通过 |
| 今日新配置300秒实车运行 | v4实际300.061秒通过，12个途经点、无故障或估计越界、四轮停车；用户确认运动和显示正常 |
| 统一保存及恢复工具 | 新图central_auto_v4_20261025保存、文件哈希校验和同位置静止重载均通过；map→laser 292次查询错误0，用户另确认显示和朝向 |
| 摄像头 | 未接入，接口见CAMERA_INTEGRATION_CONTRACT.md |

每段保存命令、参数、软件校验值、路线和日志；建图通过与重载定位通过分开记。当前活动范围保持原map坐标x=[0,6]、y=[2,8]米；从当前位置到入口的约4米路线是单独的驶入任务，不伪称始终位于此范围内。不是整图覆盖或绝对尺寸精度验收。
