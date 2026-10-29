# Jetson 手动建图与地图重载定位验收

日期：2026-10-18，Asia/Shanghai。当前仅手动建图及定位，不启动自主导航，不修改或烧录STM32固件。

## 验收结论

| 项目 | 当前结果 | 范围 |
| --- | --- | --- |
| 输入与TF | 通过 | 本轮实际运行、单一里程计及TF来源 |
| 静止 | 通过 | 记录时段内静止检查，保留运动后IMU收敛限制 |
| 手动建图 | 通过 | 本场地实际路线，用户看逐段数据后现场确认 |
| 闭环及尺寸 | 用户接受本轮实际路线数据 | 三次左转、第四直行约47–48cm；未证明严格矩形回正或完整尺寸精度 |
| 地图保存 | 通过 | 栅格及位姿图四文件、非空、哈希记录 |
| 重载定位 | 通过 | 原位初始猜测、静止及一次低速前进/后退，用户确认实车和RViz正常 |
| 持续运行 | 通过 | 本轮10分钟静止持续定位，保留偶发接收间隔及历史STATUS超时问题 |
| Nav2自主导航 | 未启动 | 后续单独进行footprint、代价地图、规划及低速控制验收 |

本记录不构成未知起点全局重定位、任意环境地图质量、绝对定位精度或温度长期性能验收。数据为传感器/算法估计，独立地面量测另行注明。

## 环境、版本与配置

- Jetson Orin Nano Super 8GB；Ubuntu22.04.5、ROS2 Humble、JetPack6.2/L4T36.4.3，ARM64（环境交接信息）。
- STM32运行版本按交接为0.18.4-wheel-speed-breakaway；本阶段未烧录或改固件。
- 本机dpkg记录：slam_toolbox 2.6.10-1jammy.20260916.165114；robot_localization 3.5.4-1jammy.20260916.054718；rmw_fastrtps_cpp 6.2.10-1jammy.20260907.212405。
- ROS_DOMAIN_ID=0、ROS_LOCALHOST_ONLY=0、RMW_IMPLEMENTATION=rmw_fastrtps_cpp；未使用有线DDS专用配置。PC仅RViz及遥控，Jetson运行机器人节点。
- 底盘命令超时200ms、STATUS超时300ms、有效IMU门控均保留；RAW v2上报偏置逐样本只换算一次，不二次扣偏、不硬编码修正，不自动校准。
- TF：base_footprint→base_link z=0.0325m；base_link→imu_link xyz=[0,0,0.140]m；imu_link→laser xyz=[0.090,0,0.055]m、yaw=pi；laser相对base_footprint高0.2275m。
- 轮径0.065m、里程计有效轮距0.395m；用户物理尺寸前后轮中心0.185m、左右0.215m，不将物理轮距直接代入滑移转向有效轮距。
- 地图分辨率0.05m；minimum_travel_distance=0、minimum_time_interval=0.5s，便于静止/纯转向时持续匹配。建图scan_queue_size=10仍为实验设置，未证明它修复过地图问题；定位参数队列1保持原配置。

## 本轮路线与对照数据

用户在约2.4×1m区域准备标记。实际完成四段前进和三次左转，命令速度0.04m/s、左转0.20rad/s；末尾未执行第四次左转。没有把目标尺寸写成实测尺寸。

| 动作 | 编码器估计 | EKF估计 | SLAM估计 |
| --- | --- | --- | --- |
| 前进1 | 80.88cm | 80.89cm | 79.85cm |
| 左转1 | 87.85° | 88.42° | 85.61° |
| 前进2 | 29.80cm | 29.79cm | 29.80cm |
| 左转2 | 88.51° | 85.80° | 84.58° |
| 前进3 | 77.14cm | 77.12cm | 76.01cm |
| 左转3 | 90.47° | 89.41° | 89.42° |
| 前进4 | 47.81cm | 47.81cm | 46.87cm |

用户确认“测量非常正确，就按你这个测量的数据，可以验收”。编码器估计由JointState角位置、轮半径和有效轮距重建；不写成额外录制的原始/wheel/odometry。SLAM使用扫描源时刻map→base_footprint TF。

本段EKF首尾位置差15.94cm、SLAM8.86cm，累计转角分别276.10°、267.10°（包含直行及停车时航向变化）。没有独立末态地面位姿真值，不能把这两个位置差当成实际回位误差；也未宣称触发算法回环约束。

另一次后退用户卷尺约80.5cm，编码器/EKF约81.23cm、SLAM79.23cm，参考差约+0.73/-1.27cm；独立前进实值未量，因此不据此做比例标定。右侧实体墙用户修正卷尺读数145.5cm，激光拟合145.43cm，只支持这一次单墙距离一致性，不宣称毫米级绝对精度。

## 地图文件与保存命令

前缀：`/home/jetson/rosdemo_maps/manual_accepted_v0184_20261018_130319`。189×304格，0.05m/格。

```bash
# Jetson端；已有唯一底盘、EKF、雷达及SLAM运行，车辆停车、遥控退出。
ros2 run nav2_map_server map_saver_cli \
  -f /home/jetson/rosdemo_maps/manual_accepted_v0184_20261018_130319 \
  --ros-args -p save_map_timeout:=15.0
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph \
  "{filename: '/home/jetson/rosdemo_maps/manual_accepted_v0184_20261018_130319'}"
```

两命令返回0，位姿图服务result=0；.yaml/.pgm/.posegraph/.data非空，PGM可读，四文件哈希记录于会话map_save/manifest.json。

## 重载定位的实际操作与结果

保持车体原位，确认无cmd_vel发布者且轮速零后，仅退出建图launch及async_slam_toolbox_node。原底盘driver3592、EKF3594、雷达driver3648均保留；旧管理器因退出策略会牵连其他launch而单独退役，未重启这些驱动。随后只启动一个localization_slam_toolbox_node，运行参数mode=localization、use_sim_time=false。

```bash
# Jetson端；仅在旧SLAM建图节点已经退出后执行，不另外启动底盘或雷达。
ros2 launch --noninteractive rosdemo_mapping localization.launch.py \
  map_file_name:=/home/jetson/rosdemo_maps/manual_accepted_v0184_20261018_130319 \
  initial_x:=0.07319413176537883 \
  initial_y:=-0.05135300658852725 \
  initial_yaw:=-1.5969326544490596
```

以上初始姿态仅是本次未挪车停车位置的SLAM估计，不是通用重启默认值。

- 静止采样60.22s，扫描600帧/10.009Hz，发现阶段后TF查询错误0；四轮速度与计数位置不变。
- SLAM约55s首尾位置差0.491cm、最大相对首点偏移0.647cm，yaw变化-0.227°；EKF yaw变化+0.0584°。这些是静止估计变化量，不是绝对误差。
- 后续短运动：前进命令跨度3.285s，EKF14.61cm/SLAM14.10cm；后退2.323s，EKF7.65cm/SLAM7.34cm。实际时长不同，末点EKF/SLAM均估计比出发点靠前约7cm，不是回位失败判据。
- 用户确认运动、松键停车、RViz地图/激光对齐均正常；最终四轮零速，cmd_vel发布者0。
- /odom仅EKF；TF消息GID实测odom→base_footprint仅EKF、map→odom仅定位节点；未重复启动底盘。
- 地图保存文件哈希未变，底盘没有再次STATUS超时或门控禁止。

## 保留的问题与边界

1. 更早一次矩形准备时出现ROS STATUS telemetry timeout锁存，车辆未运动。恢复会话及本轮未重现，根因仍开放；不把重启恢复等同于修复，不放宽300ms保护或自动解锁。
2. 运动后未触碰的约70s曾记录IMU累计1.24°偏航，后续稳定60s约0.00355°。与RAM静止偏置慢跟踪收敛一致，但不是充分根因证明；无温度长期保证。
3. 本次短往返观察器在运动前出现2次TF查询超前0.58/1.26ms，固定150ms查询延迟未总覆盖到包时序，不能写成错误0。仅改进只读工具，对原扫描源时刻做有界重试，未改机器人TF或时间戳。
4. 先前地图自由/未知区的射线条带不能单独用作墙面重影/建图失败依据；历史误判已在逐步记录中更正。
5. 只接受已记录场地和路线。未来Nav2前仍需另验车体footprint、障碍膨胀、代价地图、规划和低速控制。

## 10分钟静止持续运行结果

用户确认车体和轮子可保持不受触碰，PC遥控退出、RViz保持运行。2026-10-18约13:09–13:19采集，观察器时长600.82s；分析定位变化时排除最初5s发现阶段。没有校准、运动、固件或安全参数变更。

| 指标 | 实测结果 |
| --- | --- |
| 扫描 | 6003帧，源频率10.005Hz |
| IMU/EKF | 60068/30035帧，观察器IMU接收频率99.980Hz、EKF源频率49.990Hz |
| 轮子/速度指令 | 四轮速度0、关节位置变化0；cmd_vel发布者0、非零指令0 |
| SLAM位置 | 首尾差0.263cm，最大相对首点偏移0.953cm |
| SLAM航向 | 首尾变化-0.102°，全段范围0.741° |
| EKF航向 | 首尾变化-0.500°，全段范围1.116°，位置无变化 |
| IMU角速度积分 | 约-0.496°；基于观察器接收时间，不能称为硬件源时间精密积分 |
| STATUS超时/主机禁止 | 0/0；底盘最终IDLE/NONE，flags=0x0150 |
| TF查询 | 初始5s后最终失败0；10帧各等待重试1次后在原源时间查询成功，最大查询延迟约0.266s |
| 雷达健康 | RUNNING、healthy=True、rejected_scans=0、forced_stops=0，generation仍1、驱动未重启 |
| 已保存地图 | 四文件哈希未变 |
| 定位节点RSS | 12次资源快照中135864–135916KiB（约133MiB），未见持续增长 |

四个核心节点PID保持3592/3594/3648/4252，资源快照最高传感器温度约48.6°C。持续运行结束后车辆零速，系统仍为定位模式，没有启动Nav2。

有界等待仅修正观察器过早查询：原始错误记录仍保留，本段10次成功重试不是“原本从无查询超前”。观察到扫描最大源间隔0.201s、最大接收间隔0.268s、最大接收年龄0.272s，IMU最大接收间隔0.195s；不能写成完全无丢帧或无时延抖动，也未证明这些间隔的来源。本窗口未达到STATUS安全锁存，历史根因仍开放。

**持续运行通过（本次10分钟静止定位及上述边界）**。本阶段建图、原位重载定位和静止持续运行结论分别记录，完整手动阶段记录已归档。下一阶段才讨论Nav2 footprint/代价地图/规划/低速自主控制；本次没有进行自主导航验收。

## 证据目录

统一会话：`/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_after_power_restart_20261018_125123/`。

- `base_ekf.log`、`lidar.log`、`mapping.log`：原建图及底盘持续日志。
- `rectangle_retry_125428/`：实际路线capture.json/npz、analysis.json、配置/版本、用户验收决定。
- `map_save/`：命令、保存日志、哈希清单。
- `reload_localization_130419/`：切换前检查、进程记录、启动命令、定位日志、运行参数、TF来源、静止分析。
- `reload_localization_130419/motion_forward_return/`：往返原始记录、分析、工具原始版本、用户确认及TF查询说明。
- `reload_localization_130419/continuous_600s/`：600秒原始capture.json/npz、continuous_analysis.json、观察器版本、资源快照runtime_health.jsonl、分析脚本及验收状态。

完整历史分步说明见[JETSON_STEPWISE_MAPPING_REVIEW_2026-10-18.md](JETSON_STEPWISE_MAPPING_REVIEW_2026-10-18.md)。
