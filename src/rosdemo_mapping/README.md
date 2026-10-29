# rosdemo_mapping：Jetson 手动建图

此包保存小车专用参数、SLAM 启动入口和 PC RViz 配置。
官方算法通过 `sudo apt install ros-humble-slam-toolbox` 安装到 `/opt/ros/humble`，
APT 同时安装 `nav2_map_server` 等运行依赖；不需要下载另一个雷达驱动。

2026-10-15 首次手动建图和栅格／位姿图保存完成，见
[首图记录](JETSON_FIRST_MAP_2026-10-15.md)。地图视觉质量仍待单独确认。

2026-10-15 已知传感器配置：IMU 相对 base_link 为 `(0,0,0.140)` m，
雷达相对 IMU 为 `(0.090,0,0.055)` m；朝向沿用既有配置。
本包没有重复发布这些安装 TF。

## 安装与本机编译

```bash
sudo apt install ros-humble-slam-toolbox
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
colcon build --packages-select rosdemo_mapping --symlink-install
source install/setup.bash
```

## 手动启动

以下为连接准备完成后的操作命令。首次建图先保持静止、确认 PC 出图再操作键盘。
若已有底盘或雷达在运行，复用现有节点，勿重复执行对应命令。
三个 Jetson 终端均先加载环境：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
```

终端 A：底盘、EKF 与模型发布器。

```bash
ros2 launch rosdemo_localization localized_base_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

终端 B：已核对的 C1 雷达监督器。重连后先用 `ls -l /dev/serial/by-id/` 核对实际路径。

```bash
ros2 launch rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

终端 C：只启动 SLAM，既有底盘校准门控与 USB 检查继续生效。

```bash
ros2 launch rosdemo_mapping mapping.launch.py
```

TF 分工：SLAM 发布 `map -> odom`，EKF 发布 `odom -> base_footprint`，
模型发布器负责其余车体／传感器边。SLAM 消费现有 `/scan` 与 TF，
不直接订阅 IMU，也不直接驱动车辆。
不运行 AMCL、导航或其他 `map -> odom` 发布器。

PC 本机（替换为 Jetson 当前 IP，示例为此前的 192.168.43.3）：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_mapping/rviz/mapping_remote.rviz ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/mapping_remote.rviz
```

Fixed Frame 为 `map`，地图订阅 `/map`；PC 仅运行 RViz。
出图正常后再由用户运行既有安全键盘，先低速走一小圈回到附近起点。
长按前注意留有空间，k 停车；不要由脚本自动发送运动指令。

首轮已使用 0.04 m/s 完成；用户要求稍微提速后，在加载上述环境的 Jetson 交互终端使用：

```bash
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  -p linear_speed_m_s:=0.06 -p angular_speed_rad_s:=0.20
```

只启动一份键盘，切换参数前先 k 停车、Ctrl+C 退出原键盘。该参数仅影响这份键盘会话。

若终端长按仍走走停停，使用 [PC 本地遥控窗口](../../docs/PC_KEYBOARD_CONTROL.md)。
该窗口直接读取按住／松开状态，避免终端重复字符间断触发 180 ms 停车；
运行窗口前先退出上述终端键盘。

## 保存地图

用户停车后保存；每次换用新文件名前缀，避免覆盖已有地图：

```bash
mkdir -p ~/rosdemo_maps
ros2 run nav2_map_server map_saver_cli -f ~/rosdemo_maps/first_map
# 可选：同时保存可继续建图的位姿图；文件名前缀同样不要复用已有结果。
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph \
  "{filename: '/home/jetson/rosdemo_maps/first_map'}"
```

栅格地图通常生成 `.yaml` 与 `.pgm` 文件，位姿图另存 `.posegraph` / `.data`。
先退出键盘并确认停车，保存后再停止 SLAM、雷达和底盘。
仅编译此包不代表实车建图通过；首次地图质量和保存结果另行记录。

参数参考：[SLAM Toolbox Humble 官方配置](https://github.com/SteveMacenski/slam_toolbox/blob/humble/config/mapper_params_online_async.yaml)。
使用 5 cm 分辨率。2026-10-15 本机排查发现：静止轮速为零时 IMU 残余角速度使
EKF yaw 漂移，但非零 minimum_travel_distance 会在 Humble 异步前置筛选中
阻止静止／纯转向扫描进入匹配，导致地图保持原样、激光点持续转离墙面。
因此改为 `minimum_travel_distance=0.0`、`minimum_time_interval=0.5`，
按时间限频到约 2 Hz，让静止时仍能利用雷达修正 map -> odom。
这会持续增加扫描节点，长时间建图要关注内存和位姿图大小；
它不消除 IMU 本身的残差，也不修改 `/imu/data_raw` 或底盘保护。
原参数及前后采样保存在 `logs/mapping/alignment_review_2026-10-15/`。

## 保存后仅定位（待实车验收）

先停车、退出遥控并停止原来的 mapping.launch.py，保留唯一底盘、EKF、模型和雷达。
`localization.launch.py` 只启动官方 `localization_slam_toolbox_node`，不启动 Nav2。
必须给出绝对位姿图前缀和已知初始地图位姿；缺少任一 .posegraph/.data 文件时拒绝启动：

```bash
ros2 launch rosdemo_mapping localization.launch.py \
  map_file_name:=/home/jetson/rosdemo_maps/本次已验证的地图前缀 \
  initial_x:=0.0 initial_y:=0.0 initial_yaw:=0.0
```

上面的零位姿只是命令格式，实际值必须取本轮确认的起点/停车位姿，不能照抄猜测。
本功能准备完成不代表“重载定位通过”；按
`docs/MANUAL_MAPPING_LOCALIZATION_ACCEPTANCE_2026-10-16.md` 分阶段记录实测结果。
