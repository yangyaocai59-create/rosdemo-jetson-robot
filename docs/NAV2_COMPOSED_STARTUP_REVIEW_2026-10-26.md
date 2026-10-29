# 限定范围启动失败：Nav2组件方式调整

## 原会话

`~/rosdemo_room_sessions/room_20261026_151402` 正确生成新地图配置，
ROS范围[0,6,-9,1]，即前6m、左1m、右9m；无resume、未发运动目标。
底盘IDLE/NONE、四轮0、CRC0，之前授权的一次故障清除仍有效，本次没有再次清故障。

关键错误：`planner_server/get_state service client: async_send_request failed`，
生命周期管理器拒绝启动，守护结束整栈，所有硬件进程退出。
Humble安装头文件nav2_util/service_client.hpp显示该消息也用于future等待超时，
不能按字面宣称请求发送本身失败。get_state默认等待2秒。
只确认状态查询没有按期返回；未抓包或调度剖析，不认定唯一底层原因。

原始实现参考：
[Humble 1.1.20生命周期服务客户端](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_util/include/nav2_util/lifecycle_service_client.hpp)、
[future等待实现](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_util/include/nav2_util/service_client.hpp)。

## rosdemo_navigation 0.1.2

改为标准Humble组件插件：controller、planner、BT、velocity smoother、collision monitor、
生命周期管理器共用component_container_isolated进程/ROS上下文，各组件独立执行器。
减少导航内部跨进程服务与发现路径，不更换RMW或系统Nav2二进制。

配置文件同时传给容器与组件；Humble内部costmap子节点从进程ROS参数读取配置。
保留原话题名称/映射、TF与传感器时间、速度上限、停车区、4秒bond、禁止自动重连，
以及外置激光速度守护和启动确认。rclcpp intra-process comms保持默认false，
没有改 transient-local 地图QoS。底盘/EKF/雷达/SLAM/录制不在此容器中。
容器或启动守护意外退出时结束整个launch，不自动重启运动。

参考[官方Humble组件加载](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_bringup/launch/navigation_launch.py)、
[官方容器配置文件传递](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_bringup/launch/bringup_launch.py)、
[各组件独立执行器](https://github.com/ros2/rclcpp/blob/humble/rclcpp_components/src/component_container_isolated.cpp)。

## 验证结果，分开记录

本机colcon编译成功；独立域94、LOCALHOST_ONLY=1、合成地图/TF/odom/scan，
使用失败会话原nav2.yaml（包含真实范围keepout配置），enable_motion=false。
没有启动真实底盘或雷达、没有发运动目标。

1. 首个修改漏传容器级参数，costmap回落到默认base_link配置，启动检查失败。
   已补齐；失败日志保留在logs/development/nav2_composed_startup_20261026/。
2. 修正后的一次启动检查：5/5节点active、manager is_active为真、取消目标与
   startup_ready服务存在；两张代价地图发布，实际keepout检查通过。
   真实/cmd_vel发布者0，非零预览指令0，STARTUP请求1次。
3. 同次检查的退出注入未通过：SIGTERM进入Humble生命周期pre-shutdown回调，
   15秒内没有退出。父launch结束后隔离容器仍在，已对该测试容器单独SIGKILL清理。
   不能写为“整套检查通过”。

随后设置容器sigterm_timeout=2秒、sigkill_timeout=2秒，使用已有launch的退出升级机制
给收尾设界限；容器不承担地图/录制写盘，地图与录制仍由其他进程正常收尾。
未来崩溃注入改为SIGKILL，以区分进程死亡和软停止回调。
这些收尾改动尚未重新执行验证。按用户要求不重复启动验证；保留明确待确认项。

机器可读记录：
`logs/development/nav2_composed_startup_20261026_fixed_params/validation_status.json`。
该目录同时保存原始日志和最终源码hash。
目前无残留导航容器或真实底盘进程。完整实车建图和最终退出收尾仍待确认，
不得把隔离启动通过写成建图、返航或异常退出验收通过。

## 用户执行：仍从零建图

门口位置与初始朝向、看护和线缆条件具备时，仅在Jetson终端执行：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

没有代为启动此命令。新建会话、空白地图、以当前点为家，输入稳定后自动开始；
速度与返航配置保留。PC继续使用room_mapping.rviz。
