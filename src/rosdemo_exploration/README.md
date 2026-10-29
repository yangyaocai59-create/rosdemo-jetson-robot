# 自动探索建图：Jetson 运行，PC 可视化

2026-10-25：固定入口及摄像头预留接口见[自动建图架构](../../docs/AUTOMATIC_MAPPING_ARCHITECTURE.md)。SLAM补丁v4在原6×6米区域实际运行300.061秒通过，12个途经点、正常停车；新图保存与同位置静止重载定位分别通过，用户确认显示对齐。旧版本地图超时失败保留，原6秒门控不改。详见[当日验收记录](../../docs/AUTOMATIC_MAPPING_ACCEPTANCE_2026-10-25.md)。有限已知区域巡行通过，不等于完整前沿覆盖。
见 [最新实测与保存记录](../../docs/EXPLORATION_5MIN_2026-10-24.md) 与 [当前状态](../../docs/CONTINUE_TOMORROW.md)。

组合为 SLAM Toolbox 建图 + Nav2 避障行驶 + explore_lite 自动选择已知/未知边界。
采用现有 IMU 作为转角参考，保留0.395m有效轮距，不再以轮式/IMU比例校准阻塞接入。
约7.44%的转角差异仍是未完成精度项，不能改写为精度验收通过。

## 固定速度与边界

按用户2026-10-23要求：直线巡航上限 **0.15 m/s**，转向上限 **0.40 rad/s**。
接近障碍、目标和小半径路径时由Nav2自动减速；不保证每一段都达到上限。
配置在 `config/nav2_exploration.yaml`，原人工导航配置不变。
四轮映射、轮径/轮距、IMU换算、校准门控、STATUS与命令停车超时均不改。
保留碰撞监控、雷达断流速度门控；不自动清故障/重校准，不烧录固件，不开机自启。

只在平坦、无楼梯/落差且有人看护的场地运行；单层二维雷达不能感知所有低矮/悬空障碍。
遥控必须退出。探索期间不能用另一份键盘k停车；使用下面的暂停命令，紧急情况使用车辆急停/电机断电。

## Jetson端：编译

```bash
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
MAKEFLAGS=-j2 colcon build --packages-select slam_toolbox explore_lite_msgs explore_lite rosdemo_navigation rosdemo_exploration --symlink-install --executor sequential --allow-overriding slam_toolbox
source install/setup.bash
```

源码版本和本地ROS补丁见 [UPSTREAM.md](UPSTREAM.md)。仅编译不等于实车探索通过。

## Jetson端：唯一启动入口

先关闭已有底盘/定位/建图/Nav2及遥控。入口会检查重复节点与/cmd_vel发布者。
一次启动唯一底盘/EKF/模型、C1雷达、新SLAM、Nav2、探索节点；不加载旧地图。
默认是**速度输出隔离、探索暂停**，无需开启Jetson可视化：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 launch rosdemo_exploration bringup.launch.py
```

确认静止显示和真实场地后，先正常退出预览，再用同一入口启用真实速度输出：

```bash
ros2 launch rosdemo_exploration bringup.launch.py enable_motion:=true max_run_s:=60.0
```

该命令启动后仍暂停、不发探索目标。待/map、/scan、/odom、TF及唯一速度出口就绪，明确开始：

```bash
ros2 service call /exploration/set_enabled std_srvs/srv/SetBool '{data: true}'
```

本次探索最多60秒，时间从开始服务成功时计算，超时暂停并取消当前导航目标。
这不是声称60秒完成整个场地地图。后续实测后可显式延长max_run_s，最大3600秒。
也可提前暂停（任何时候都允许）：

```bash
ros2 service call /exploration/set_enabled std_srvs/srv/SetBool '{data: false}'
ros2 topic echo /exploration/state std_msgs/msg/String
```

新地图、扫描、odom、TF过期，意外速度发布者或探索节点重复等会暂停并取消目标。
真实模式下底盘FAULT/ESTOP或健康诊断过期也会暂停，故障下拒绝开始；不自动清故障。
节点退出触发整个本次launch退出。保留底盘独立安全门控，ROS暂停不替代硬件急停。
探索读取全局代价地图，包括膨胀和障碍；规划继续禁止穿越未知区域，无法到达的边界会失败/跳过。
“没有可达边界”只表示本次算法停止，不能单凭状态宣称所有区域均已覆盖。
不自动返回起点、不启动自动倒车/旋转脱困。

## PC桌面本地终端：只打开RViz

不是Jetson，也不是SSH终端。关闭旧RViz，再执行：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_exploration/rviz/exploration_remote.rviz ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/exploration_remote.rviz
```

后续PC只需最后四行，地图来自当前Jetson，新启动的SLAM不会自动加载旧地图。
查看地图、扫描、模型和TF及“Exploration frontiers”，不额外点击导航目标、不启动遥控。

## 保存与收尾（Jetson端）

先暂停并确认车轮停止，再保存到新前缀，旧地图不覆盖：

```bash
ros2 service call /exploration/set_enabled std_srvs/srv/SetBool '{data: false}'
mkdir -p ~/rosdemo_maps
ros2 run nav2_map_server map_saver_cli -f ~/rosdemo_maps/auto_第一次的新名称
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph "{filename: '/home/jetson/rosdemo_maps/auto_第一次的新名称'}"
```

保存.yaml/.pgm及.posegraph/.data后再Ctrl+C退出launch。
本轮自动探索是否通过、保存是否成功、重载定位是否通过分别记录，不混为一项。

## 从已保存位姿图继续建图

默认启动仍为新建图，不会自动选择磁盘上的旧地图。续建可显式传入
`slam_params_file:=/absolute/path/to/mapper_resume.yaml`。
该文件以本包 `config/mapper_exploration.yaml` 为基础，保留 `mode: mapping`，
另设 `map_file_name` 为保存前缀，`map_start_pose: [x, y, yaw]` 为确认过的当前地图位姿，
并设 `map_start_at_dock: false`。必须同时存在非空 `.posegraph` 和 `.data`。
只有栅格 `.yaml/.pgm` 不能继续原位姿图。

续建启动后先保持探索暂停，检查载入日志、地图大小和当前位姿，再通过开始服务行驶。
启动时间上限由 `max_run_s` 给定；本版本不支持在运行中仅用 `ros2 param set` 改变计时字段。
上限变更时先保存并确认静止，再正常重启与续接；不能把ROS参数显示值当作内部计时已变。
旧续建参数文件中的起始位姿不能代表后续行驶后的停车位置，不得原样用于下一次恢复。

2026-10-23的第二段探索前已实际验证原位续建：载入之前的位姿图、保留约43461个已知格，
静止位置与保存前一致。它不是搬动车体后的全局重定位或尺寸精度验收。

当前探索参数中RPP起转加速度8.0用于消除其低反馈限幅卡在0.03rad/s的情况，
实际命令渐变仍由必经速度平滑器限制为0.6rad/s²，命令上限仍0.40rad/s。
探索配置要求工作空间中的SLAM 2.6.10运行时补丁v4：开启occupancy_grid_snapshot、1秒重绘请求周期、两线程栅格渲染及restamp_tf，TF广播余量0.2秒；
publish_graph=false只关闭未使用的图节点可视化及其锁等待，do_loop_closing=true保留闭环。地图源时间戳及原6秒时效门控不变。
距离阈值0.05m和角度阈值0.1rad以“平移或转向”门控扫描，减少静止重复入图。
传感器及匹配位姿保留原时间戳，广播的是保持的map→odom估计；扫描、地图和底盘安全门控保留。
原apt 2.6.10不支持这些新选项，仍保留于/opt/ros/humble；启动入口检查已安装补丁标记，
避免把未修改的旧二进制误认为支持新参数。见[运行时补丁说明](../slam_toolbox/ROSDEMO_RUNTIME_PATCH.md)。
启动顺序为先加载图、5秒后底盘、8秒后雷达、16秒后Nav2，探索仍默认暂停。
构建/单元测试/静止通过不等于完整实车长段通过，以最新验收记录为准。

## 已知范围巡行（固定地图，可选模式）

`external_navigation:=true` 启用外部途经点监督，停止启动 `explore_node`；需同时给出地图坐标 `patrol_bounds:=[xmin,xmax,ymin,ymax]`。`slam_mode:=localization` 改用定位可执行文件，`slam_params_file` 必须包含已保存的非空posegraph/data前缀与当前确认过的 `map_start_pose`。默认仍为mapping与前沿探索。

启动后仍暂停。`tools/bounded_waypoint_trial.py ROUTE_JSON OUTPUT_DIR --allow-motion` 每次最多300秒，独立监督器核对边界、1秒心跳、原输入时效、底盘健康与唯一速度出口，超时取消导航。客户端仅发送Nav2目标，不发布底盘速度；路径应先经仅规划检查。不能用旧路线或起始位姿直接启动已搬动的车。

本模式沿已知地图顺序巡行，不能称为自动探索覆盖；定位模式也不支持保存新posegraph，应保留来源地图并另存当前停车位姿、配置与日志。实测见[中央6米范围记录](../../docs/CENTRAL_PATROL_6M_2026-10-24.md)。
