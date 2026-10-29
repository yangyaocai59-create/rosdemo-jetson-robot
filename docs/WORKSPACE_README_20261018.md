> **继续入口（2026-10-18）**：先阅读 [明天继续与关机检查点](docs/CONTINUE_TOMORROW.md)。当前地图为 fresh_manual_20261018_172344，待办是控制循环频率告警；旧地图路径仅供历史记录。

# Jetson 小车基础工作区

当前包含 `rosdemo_base`（STM32 底盘通信、里程计、键盘控制）、
`rosdemo_description`（机器人模型、TF、RViz）和
`rosdemo_localization`（轮速与 IMU 融合），以及 `sllidar_ros2`／`rosdemo_lidar`（雷达驱动与监督）、
`rosdemo_mapping`（SLAM 建图配置）。
适用于 Ubuntu 22.04 / ROS 2 Humble。

PC 每次打开可视化的固定命令为 `bash ~/rosdemo_rviz/start_rviz.sh`；
首次复制脚本和配置见 [PC RViz 启动说明](docs/PC_RVIZ_START.md)。
Jetson 不运行可视化，相关节点仍手动启动。

2026-10-15 15:22，因 PC 看到上一轮持续运行的 SLAM 地图，已另存当前地图并
单独重启建图，开始新一轮地图；底盘／EKF／雷达保持运行，原地图文件未覆盖。
当前进程见 `logs/mapping/current_processes.json`，详见
[新一轮建图记录](src/rosdemo_mapping/JETSON_FRESH_MAP_2026-10-15.md)。

随后确认静止时地图／激光偏离也存在于 Jetson 本机：IMU 残差叠加 SLAM 平移筛选，
使静止扫描不再更新匹配。已改为按时间最多约 2 Hz 匹配并完成一分钟本机静止对比，
最新点到占用格中心距离中位数约 2.3 cm，map 下航向总变化约 0.17°。
原始 IMU／odom 仍有偏航，不代表 IMU 残差已解决；导航和运动对齐尚未验收。
详见 [本机地图／激光对齐记录](src/rosdemo_mapping/JETSON_SCAN_ALIGNMENT_2026-10-15.md)。

随后地面短动作，用户确认无可见激光偏离，但仍有顿挫。
本轮查到远端控制包最长 422 ms 间断，对应 7 次保护停车；本机轮反馈和 IMU 同期连续。
Jetson Wi-Fi 省电已由用户临时关闭，短时 ping 最大延迟从 279 ms 降至 44 ms，
PC 设置未改。实车改善仍待一次短直行确认，见
[运动顿挫排查](src/rosdemo_mapping/JETSON_MOTION_STUTTER_2026-10-15.md)。
后续短动作仍出现控制包间断，已确认只关闭 Jetson 省电不足。
PC 随后也由用户确认 on -> off，当前改为
[静止 DDS 链路探针](docs/PC_LINK_PROBE.md) 排查，暂不继续行驶测试或导航。

2026-10-15 新增 [rosdemo_navigation 配置](src/rosdemo_navigation/README.md)，
在 Jetson 原生编译通过。默认仅输出到独立预览话题，不控制车轮；
Nav2 系统依赖已安装，地图视觉确认、静止预览及实车导航待完成，
见 [导航准备记录](src/rosdemo_navigation/JETSON_NAV2_PREPARATION_2026-10-15.md)。
当前仍运行既有底盘、雷达和 SLAM；没有启动 Nav2 或自动探索。

2026-10-15 已创建并在 Jetson 编译建图配置包，参数、SLAM 单独启动入口、PC RViz 和保存地图命令见
[手动建图说明](src/rosdemo_mapping/README.md)。系统 `slam_toolbox` 2.6.10 与
`nav2_map_server` 1.1.20 已安装，首次启动已生成静止地图。
实测发现当次静止陀螺残差约 0.025874 rad/s（5 秒 EKF yaw 变化约 7.38°），
用户确认车体未动、仅改变过安装位置。经用户明确授权，执行一次约 5 秒静止校准成功，
随后 5 秒 EKF yaw 变化约 0.042°，正常重启定位／SLAM 后恢复静止出图。
原始记录见 `logs/mapping/first_map_2026-10-15_132033/`。
之后完成一轮新的手动建图，栅格和位姿图均保存至
`~/rosdemo_maps/first_map_2026-10-15_142829.*`；本轮没有底盘 ERROR。
用户希望后续稍微提速，键盘直行参数采用 0.06 m/s，转向 0.20 rad/s。
命令、数据范围与尚未确认的地图质量见
[首图记录](src/rosdemo_mapping/JETSON_FIRST_MAP_2026-10-15.md)。

终端长按出现周期停顿的问题已定位到键盘指令反复归零；新增
[PC 按住／松开遥控窗口](docs/PC_KEYBOARD_CONTROL.md)，直接读取物理键态，
松键与失焦停车，底盘通信保护不变。用户反馈 PC 遥控仍有轻微顿挫，
同步指令／反馈记录未覆盖该动作，原因未闭合，不能记为匀速效果已通过。

2026-10-14 当前 IMU 为 SPI MPU6500，STM32 为 0.14.2。
只读解码、恢复门控、架空五次启停及完全断电后的两次启停通过；
`bias=1、cal_result=0` 正常放行，无重复零偏扣除或自动重校准。
静止偏航残差仍在，当前短测试不代表航向精度验收。测试节点已停止、串口已释放。
命令和证据见 [MPU6500 接入验收](src/rosdemo_localization/docs/JETSON_MPU6500_ACCEPTANCE_2026-10-14.md)。
下方更早的 IMU 数据属于历史硬件与固件阶段。

同日补齐一次简短地面转向联调：新 IMU 与 EKF 转向一致，用户确认 PC RViz 表现正常，
1318/1318 帧扫描在缓存预热后按源时间戳查询 TF 成功。
见 [地面转向记录](src/rosdemo_lidar/JETSON_GROUND_TURN_2026-10-14.md)。

定位融合已完成本机影子测试及手动正式切换，最新实际命令和结果见
[Jetson 正式切换验收记录](src/rosdemo_localization/docs/JETSON_AUTHORITATIVE_ACCEPTANCE_2026-10-12.md)。
正式模式由 EKF 唯一发布 `/odom` 和里程计 TF，原始轮速在 `/wheel/odometry`。

后续十分钟检查发现侧向速度方差失控，已加入现有 `vy=0` 的有限方差约束，
本机重编译并完成完整 600 秒复测。偏航仍有漂移；三组 80 cm 误差不一致，保留轮径。
后两组启停正常，一次未触碰时的静止编码器计数变化待复查，
详见[十分钟稳定性与距离标定记录](src/rosdemo_localization/docs/JETSON_STABILITY_10MIN_2026-10-12.md)。
当前仅手动运行，未配置开机自启和导航。下方独立底盘键盘流程适用于基础检查或回退，
使用前先停止正式 launch，避免重复启动底盘。

整机重启与车辆断电恢复已完成一轮验收，命令、结果和范围见
[重启与断电恢复记录](src/rosdemo_localization/docs/JETSON_REBOOT_ACCEPTANCE_2026-10-12.md)。
后续雷达型号为 RPLIDAR C1M1-R2、USB 连接，准备信息见
[硬件迁移计划](docs/HARDWARE_PLAN.md)。

雷达已在 Jetson 本机编译，71 项软件检查通过；独立域扫描、80 cm 墙面距离一致性、
一次 USB 自动恢复与正常退出检查完成。2026-10-13 已补齐实物前方／右侧方向检查，
暂定安装 TF 由既有模型发布器唯一发布，平移尺寸待后续实测修订，
详情见[Jetson 雷达验收记录](src/rosdemo_lidar/JETSON_ACCEPTANCE_2026-10-12.md)。

同日完成正式定位与雷达的手动静止联调：单一里程计及其 TF 来源确认，
扫描预热后 280/280 帧可按源时间戳查询完整 TF，测试已停止并释放串口。
静止偏航漂移仍存在；详见[联调验收](src/rosdemo_lidar/JETSON_INTEGRATED_ACCEPTANCE_2026-10-13.md)。

用户确定由 PC 运行 RViz，Jetson 只运行机器人节点。
PC 话题发现已验证，用户确认 RViz 模型、激光和 TF 均正常；运动中的观察待做。
远程配置、两端命令和证据范围见 [PC RViz 指南](docs/PC_RVIZ_2026-10-13.md)。

## 运行依赖

模型启动需要 `ros-humble-xacro`，只有源码编译成功还不能说明该运行依赖已安装。
配置好 ROS 2 APT 源后执行：

```bash
sudo apt-get update
sudo apt-get install ros-humble-xacro
source /opt/ros/humble/setup.bash
ros2 pkg prefix xacro
```

若提示找不到包，请先按 [ROS 官方源配置说明](https://github.com/ros-infrastructure/ros-apt-source)
安装适用于 Ubuntu Jammy 的 `ros2-apt-source`，再更新软件索引。

## 编译与离线检查

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
colcon build --packages-up-to rosdemo_localization --parallel-workers 2
source install/setup.bash
export XML_CATALOG_FILES="$PWD/tools/ros-package-schema/catalog.xml"
colcon test --packages-select rosdemo_base rosdemo_description rosdemo_localization
colcon test-result --verbose
```

XML 清单检查使用 `tools/ros-package-schema` 内缓存的官方规则，仍执行完整校验，
无需在测试时联网获取规则。

## 键盘控制

本驱动要求 STM32 使用包内描述的 USB CDC 协议 v1，串口配置为 115200。
首先用 `ls -l /dev/serial/by-id/` 核对 STM32 的实际设备标识，不能直接套用旧电脑的标识。
在终端一启动底盘驱动（把 `<实际设备标识>` 替换成查到的名称）：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
ros2 launch rosdemo_base base_driver_release.launch.py device:="/dev/serial/by-id/<实际设备标识>"
```

启动文件会配置和激活生命周期节点；驱动在串口连接并同步健康状态后才接收运动指令。
在终端二确认节点为 `active`，然后启动键盘节点：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
ros2 lifecycle get /rosdemo_base_driver
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  --params-file ~/rosdemo_jetson_ws/src/rosdemo_base/config/keyboard_teleop.yaml
```

`i` 前进，`,` 后退，`j/l` 原地左/右转，`u/o/m/.` 组合转向；`k` 或空格停车。
默认速度为 0.04 m/s 和 0.38 rad/s。连续运动依赖终端按键重复；无运动按键 180 ms 后停车。
Ctrl-C、SIGTERM 或终端输入结束会尝试发送停车消息，并恢复终端设置。
首次实车检查按现有底盘文档将四轮架空，先确认不按键时保持停止。

若出现 `unsafe STM32 runtime status`，驱动会锁定当前连接的运动权限，
即使后续状态回到 `IDLE / NONE`，也继续拒绝键盘命令。
查看该错误行中的 `controller_fault`、`flags` 等字段，排查触发原因。
恢复测试时先退出键盘节点，确认小车停止并处理故障，再退出并重新启动底盘驱动；
等待握手成功和 `motion gate ready` 后重新启动键盘节点。
重启用于重新建立安全会话，不代表触发原因已经消除。

终端三可选打开 RViz，真实底盘运行时只使用 `rviz.launch.py`：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
ros2 launch rosdemo_description rviz.launch.py
```

仅查看静态模型时，先停止底盘驱动，再使用 `display.launch.py`；无图形环境可传
`use_rviz:=false`。开发版 `base_driver.launch.py` 不自动激活节点，日常键盘测试使用上面的发布版启动方式。

## 测试范围与硬件参数

源码中原有的 2026 年 9 月验收记录来自移入前的环境，不代表已在本 Jetson 验证。
现有轮径 0.065 m、有效轮距 0.395 m、编码器 1560 counts/revolution 先保留，需与实际底盘确认。
模型的物理轮距 0.210 m 与标定后的有效轮距用途不同，不应强行改成相同值。

构建不会安装或启用 systemd 服务。需要开机启动时，再按模板创建
`/etc/rosdemo-base.env` 并配置 `ROSDEMO_DEVICE`，手动测试通过后再安装服务。
