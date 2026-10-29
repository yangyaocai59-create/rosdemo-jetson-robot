# Jetson Nav2 准备记录

日期：2026-10-15，Asia/Shanghai。

用户授权按“手动建图检查 → Nav2 人工指定目标 → 自动探索”的顺序推进。
本记录为配置准备，不代表导航、地图精度或自主探索验收通过。

后续更新：用户已完成安装，Jetson `dpkg-query` 再次确认
`ros-humble-navigation2` 和 `ros-humble-nav2-bringup` 均为 install ok installed、
版本 1.1.20。下文“尚无”是首次准备时的状态，当前安装依赖步骤已完成。
用户要求固定 PC 可视化命令，已准备 `tools/pc/start_rviz.sh`；
地图视觉确认、退出 PC 遥控、静止预览和实车导航仍待完成。

## 实际检查

`dpkg-query` 确认仅有 nav2_common、map_server、msgs、util 和 SLAM Toolbox，
尚无 navigation2 / nav2_bringup。APT 提供适用 Jammy ARM64 的 1.1.20 候选版本。
已请用户在 Jetson 本机安装：

```bash
sudo apt install ros-humble-navigation2 ros-humble-nav2-bringup
```

独立只读观察约 5 s，域 0、Fast DDS、允许局域网通信，未创建速度发布者：

- `/odom` 唯一发布者 rosdemo_ekf；`/scan` 唯一发布者 c1_supervisor；
  `/map` 唯一发布者 slam_toolbox。
- 底盘 IDLE、无运行／控制器故障、flags=336（0x0150）、请求速度均为零。
- 取得 41 条 scan 和 251 条 odom，帧为 laser 与 odom/base_footprint。
- 当时 `/cmd_vel` 仍有 PC 遥控发布者 rosdemo_pc_keyboard_teleop，
  实车模式启动前必须由用户退出，不能与导航同时控制。
- 已有地图四文件保留：`~/rosdemo_maps/first_map_2026-10-15_142829.*`。
  墙面对齐和闭环视觉质量仍待用户确认。

证据：`logs/navigation/preparation_2026-10-15/live_readonly_snapshot.json`。

## 已完成的工作

新增 rosdemo_navigation，仅管理导航节点，不重新启动底盘、EKF、模型、雷达或 SLAM。
复用实时 `/map`、`/scan`、`/odom` 和既有 TF；不启动 AMCL / map_server。
默认 `enable_motion=false`，最终命令发布到 `/navigation/cmd_vel_preview`，
底盘不订阅；只有显式 true 才输出 `/cmd_vel`。启动文件不发送目标。

初始采用 Navfn + Regulated Pure Pursuit、20 Hz 速度平滑及激光碰撞监控；
上限 0.08 m/s、0.20 rad/s。使用显式车体轮廓，暂不允许穿越未知区，
无自动倒车／旋转脱困行为。轮廓仍应核对实车外伸线缆／支架。

特别核对 Humble 源码：碰撞监控 source_timeout 不能直接当作断雷达停车保证；
配置代价地图观测有效期和平滑器命令超时后，仍需实际验证断流停车。
底盘原有 USB、STATUS、命令超时、IMU 门控均未更改。

PC RViz 配置使用标准 SetGoal 工具，不依赖 PC 上的 Nav2 RViz 插件。
命令按 PC／Jetson 分别写在 README。

## 实际编译与检查

```bash
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
colcon build --packages-select rosdemo_navigation --symlink-install
source install/setup.bash
ros2 launch rosdemo_navigation navigation.launch.py --show-args
```

Jetson 原生编译通过（1 package），启动参数检查通过，默认 enable_motion=false。
Python 语法、包与行为树 XML、参数及 RViz YAML 可解析；静态检查确认预览输出、
速度上限和不包含自动旋转／倒车恢复。完整插件加载尚不能检查，因运行依赖未安装。
日志为同目录 `build.log`、`launch_arguments.log`、`static_checks.json`。

本次没有启动 Nav2 进程、发送导航目标、实车非零速度、重校准、烧录或系统自启变更。
既有底盘、雷达、SLAM 保持运行。

## 下一步

1. 用户确认 Jetson 安装完成，PC 地图基本对齐，退出遥控、小车停稳。
2. 默认预览：检查节点 active、TF、代价地图、轮廓、停障区和路径，
   以及 Nav2 对扫描断流的零速输出；预览不驱动车轮。
3. 通过后安排有人在场的短距离人工目标、取消停车、转向和绕障测试。
4. 实车导航验收后再配置 explore_lite；暂不安装探索器、不启用系统自启。
