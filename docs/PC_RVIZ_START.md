# PC 固定 RViz 启动命令

这份脚本只在 PC 桌面运行。它加载 PC 的系统 ROS 2 Humble、域 0、
ROS_LOCALHOST_ONLY=0、Fast DDS，并打开同目录的 navigation_remote.rviz。
不需要每次 source 或复制配置，不依赖 Jetson 的 ARM64 构建产物。

## 首次准备：PC 端

在 `yang@yang-Dell-G15-5511` 的本地终端执行，不能是 SSH 到 Jetson 的终端：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/tools/pc/start_rviz.sh \
    jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_navigation/rviz/navigation_remote.rviz \
    ~/rosdemo_rviz/
bash ~/rosdemo_rviz/start_rviz.sh
```

## 以后每次：PC 端

```bash
bash ~/rosdemo_rviz/start_rviz.sh
```

只需运行一份 RViz。文件已在 PC 后，日常启动不再需要 SSH 密码或固定 Jetson IP；
两台机器仍需在能互通且允许 DDS 发现的网络上。
配置更新时再复制相应文件，不用重复安装 RViz。

这个命令只打开实时显示，**关闭或重开 RViz 不会开始一轮新建图**。
如果 Jetson 上一轮 SLAM 一直运行，RViz 就会继续显示它已累积的 `/map`；
RViz 配置本身不读取旧的 `.yaml` / `.pgm` 地图文件。
需要重新建图时，在 Jetson 先另存当前栅格与位姿图，再只重启 SLAM，
保留底盘、EKF 和雷达；不要为清地图重复启动底盘。

默认固定坐标为 map，显示地图、模型、激光、TF、里程计及导航相关图层。
Nav2 未启动时，导航路径和代价地图没有数据是正常现象。
这里只提供标准 `2D Goal Pose` 工具，不依赖 Nav2 RViz 插件；
实车导航验收前先不要点击目标。

## Jetson 端

这个 PC 命令不会启动 Jetson 的底盘、雷达、SLAM 或 Nav2。
Jetson 重启后仍需按已确认的步骤手动启动相关节点；当前没有配置开机自启。
只启动底盘和雷达、不运行 SLAM 时，RViz Fixed Frame 可临时改为 odom。

2026-10-15：脚本在 Jetson 只做 Bash 语法和无显示／SSH 环境拒绝检查，
没有在 Jetson 打开 RViz；PC 窗口实际显示仍以用户本地观察为准。
