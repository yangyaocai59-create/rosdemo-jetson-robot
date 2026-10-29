# rosdemo_navigation：先预览，再做人工指定目标的低速导航

2026-10-23：自动探索已由独立的 [rosdemo_exploration](../rosdemo_exploration/README.md)
接入，首次60秒实车行驶/自动暂停及保存地图已完成。其命令上限0.15m/s、0.40rad/s，
使用独立参数文件；本页以下0.08m/s的人工导航配置和旧验收阶段作为历史说明保留。

当前阶段：配置准备，尚未完成 Nav2 实车验收。自动探索以后单独接入。
适用 Ubuntu 22.04 / ROS 2 Humble，算法在 Jetson，RViz 在 PC。

## Jetson 端：安装、编译

```bash
sudo apt install ros-humble-navigation2 ros-humble-nav2-bringup
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
colcon build --packages-select rosdemo_navigation --symlink-install
source install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
```

本包只启动规划器、控制器、BT、速度平滑器、碰撞监控和生命周期管理器。
复用已运行的正式底盘、EKF、模型、雷达和 SLAM，不重复启动。
现有SLAM Toolbox建图或定位节点继续提供 `/map` 和 `map -> odom`；不启动 AMCL 或第二份 map_server。
Nav2 参数中的 `autostart` 只指本次启动的节点生命周期，不是系统开机自启。

2026-10-18已完成本场地手动建图、原位重载与短直线定位及10分钟静止持续运行，
范围与限制见[正式报告](../rosdemo_mapping/JETSON_MAPPING_LOCALIZATION_ACCEPTANCE_2026-10-18.md)。
当前保存地图前缀为 `~/rosdemo_maps/manual_accepted_v0184_20261018_130319`，旧地图保留不覆盖。
当前Nav2仅进行速度输出隔离的footprint/代价地图预览，未验收自主运动。

## Jetson 端：预览模式（默认）

```bash
ros2 launch rosdemo_navigation navigation.launch.py
```

此模式读取真实传感器和地图，但最终速度只发布到
`/navigation/cmd_vel_preview`，底盘不订阅它。
命令链：控制器 `/navigation/cmd_vel_raw` → 平滑器
`/navigation/cmd_vel_smoothed` → 碰撞监控 → 预览话题。
没有程序自动发送目标。先核对节点 active、代价地图、TF、车体轮廓与可规划路径。
预览时小车不动，因此若发送导航目标，会因没有实际行进而超时失败；这不代表跟踪验收。

## PC 端：RViz

日常使用固定启动脚本，首次复制与以后的一条启动命令见
[PC 固定 RViz 命令](../../docs/PC_RVIZ_START.md)。

在 PC 桌面的本地终端运行，提示符应为 `yang@yang-Dell-G15-5511`：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_navigation/rviz/navigation_remote.rviz ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/navigation_remote.rviz
```

使用 RViz 自带的 `2D Goal Pose` 工具，发布 `/goal_pose`；本配置不要求 PC 安装 Nav2 RViz 插件。
不使用 `2D Pose Estimate` 重设当前 SLAM 的位置，也不在 PC 启动底盘或模型节点。

## Jetson 端：实车模式（预览和地图检查通过后）

先在 PC 按 Esc 退出遥控窗口，确认小车已停、现场有人可停机。
在未运行 Nav2 时检查 `ros2 topic info /cmd_vel --verbose`：发布者应为 0。
退出预览 launch，等节点完全退出，再启动同一个入口的实车模式：

```bash
ros2 launch rosdemo_navigation navigation.launch.py enable_motion:=true
```

最终 `/cmd_vel` 应只有 `scan_cmd_vel_guard` 一名发布者；它接收碰撞监控输出并检查扫描新鲜度。
键盘不可与此实车模式并行；其 k/空格不是 Nav2 的停车键。
首轮由人从 PC RViz 点一个约 0.5 m、已观测空地中的目标，目标朝向先与小车一致。
上限 0.08 m/s、0.20 rad/s，带加减速限制；控制器只向前行驶、允许原地转向，
行为树没有自动倒车或旋转脱困，失败时停止并检查日志。

取消目标可在 Jetson 另一终端（或 SSH）执行：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 service call /navigate_to_pose/_action/cancel_goal action_msgs/srv/CancelGoal '{}'
```

正常停止顺序是取消目标、确认停车，再 Ctrl+C 退出 Nav2。
USB／底盘故障、校准门控继续由已有底盘处理，不自动清故障、不自动校准。
需要立即停车时使用车辆既有急停或关闭电机动力供电；DDS 取消服务依赖网络。

## 待实测参数和验收范围

- 2026-10-18用户实测整车包络：相对四轮矩形中心向前0.16m、向后0.165m，
  左右各0.13m（长0.325m、宽0.26m），全局和局部costmap使用同一矩形。
  另加0.01m padding；车体包络或设备位置变化时重新核对。
  当前准备及预览进度见[JETSON_FOOTPRINT_PREPARATION_2026-10-18.md](JETSON_FOOTPRINT_PREPARATION_2026-10-18.md)。
- 激光停障区域 x=[-0.28,0.30] m、y=[-0.23,0.23] m；超过 2 个点即停车。
  先检查区域内没有车上物体造成常驻点。Humble 的碰撞监控 `source_timeout=0.5`
  只控制旧扫描是否参与计算，不能单凭它宣称雷达断连会主动停车。
  本配置另设代价地图观测有效期 0.4 s、平滑器命令有效期 0.2 s；
  雷达断连后的控制链停车行为必须单独验证后才能用于自主运动。
- 规划暂时禁止穿越未知栅格。接自动探索时再依据实际边界目标调整，不能直接拿此配置当探索验收。
- 使用平坦室内场地。单平面雷达无法完整覆盖台阶、悬空障碍和扫描面以下物体。
- 待完成：地图视觉质量、预览 active/TF/代价地图/规划、人工目标到达及取消停车、
  转向与绕障。通过后再配置 `explore_lite`，不配置开机自启。

参考：
[Nav2 Humble 参数](https://github.com/ros-navigation/navigation2/blob/humble/nav2_bringup/params/nav2_params.yaml)、
[Humble RPP](https://github.com/ros-navigation/navigation2/tree/humble/nav2_regulated_pure_pursuit_controller)、
[Humble 碰撞监控参数](https://github.com/ros-navigation/navigation2/blob/humble/nav2_collision_monitor/params/collision_monitor_params.yaml)。

2026-10-18：当前新地图前缀为 `~/rosdemo_maps/fresh_manual_20261018_172344`，先前验收地图已按用户要求删除。两张代价地图TF等待容差改为0.5秒，静止预览对照通过；运动回归待完成。见 [TF过滤排查记录](JETSON_TF_FILTER_REVIEW_2026-10-18.md)。

## 2026-10-19 静止传输复查

Jetson 的 navigation.launch.py 现默认对子进程加载 config/fastdds_udp.xml，使用 UDPv4，话题 QoS 与同步发布模式不变。检查点恢复脚本在 ROS 初始化前加载同一已校验配置；PC RViz 继续使用原 RMW 和命令，无需复制 XML。此改动通过静止隔离预览，尚不能代替新驱动与传输组合的实车启停或长期运行验收。

详见工作空间 docs/JETSON_TF_STATIC_REVIEW_2026-10-19.md。不要从 logs 下临时计时、地图服务器或分辨率候选启动文件恢复。

## 2026-10-26：Nav2 生命周期启动等待与失败退出

`navigation.launch.py` 不再让 lifecycle manager 在节点刚出现时立即 autostart。
新增 `nav2_startup_guard.py`：创建持久客户端，等待全部生命周期服务出现，
再留3秒供双向DDS发现稳定，只发送一次 STARTUP，核对5个节点均为 active、
manager 的 is_active 为真，然后通过持续存活的 `/navigation/startup_ready`
端点向独立探索监督器确认，未确认前禁止任务启用。总等待上限35秒；失败就结束整个启动，不重试
状态转换、不重启运动、不清故障或重新校准。原房间建图命令不变。

原因是一次实际启动中 `/velocity_smoother/change_state` 在服务端发送响应时超时，
manager 未继续配置后续节点，房间任务60秒后报取消目标服务未就绪。
底盘 STATUS 当时健康且请求速度始终为零。与 Fast DDS 已知服务响应发现竞争
一致，尚未通过传输抓包证明内部竞争过程。参考
[rmw_fastrtps 官方问题记录](https://github.com/ros2/rmw_fastrtps/issues/842)。

本机编译完成；隔离域94、合成地图/TF/雷达/里程计、真实Humble Nav2连续3次启动
均通过，并验证规划器配置拒绝时整栈退出。未启动实车底盘或发送运动目标。
完整记录：`../../docs/NAV2_STARTUP_REVIEW_2026-10-26.md`。

## 0.1.2：Humble组件启动

5个Nav2节点与生命周期管理器使用component_container_isolated，各组件独立执行器，
完整参数文件同时传给容器，保留原命令/话题/安全门控与独立启动确认。隔离启动确认
5/5 active及实际keepout通过；同次软停止退出注入未通过。容器已配置有限退出等待，
尚未复验此收尾设置，不把启动检查写成完整实车或异常退出通过。详见
[最新排查记录](../../docs/NAV2_COMPOSED_STARTUP_REVIEW_2026-10-26.md)。


## 0.1.3：生命周期关闭后受控进程退出

专用nav2_managed_container仍加载官方Nav2组件并各用独立执行器，
先请求一次ManageLifecycleNodes.SHUTDOWN，确认后关闭ROS上下文，
再以退出码结束进程。刻意不执行第三方组件析构/dlclose，资源由OS回收；
地图与录制写盘仍由其他进程负责。这不是完整C++析构验收，不靠SIGKILL收尾。
SHUTDOWN未确认返回非零、清理超时12秒返回124；不自动重启或重新启用运动。
原速度话题、时效门控、停止区、参数传递、startup_ready确认均保留。

首次退出改进在组件析构阶段-11失败，原始日志保留；改为进程级资源释放后，
只补验退出：SHUTDOWN确认、0退出、约2.74秒，无SIGKILL/残留。
本轮未执行真实导航或建图。
[完整记录](../../docs/FRONTIER_EXIT_IMPROVEMENTS_2026-10-26.md)。


## 0.1.4：启动守护的重复中断清理

finally中忽略后续SIGINT，防止终端/launch重复中断打断ROS节点清理。
仅改变关停路径，启动校验、门控和运动配置不变。真实静止主栈Nav2本体已0退出；
辅助进程专项重复中断检查通过，修正后的整栈组合待下一次任务结束确认。
[记录](../../docs/ROOM_SHUTDOWN_REVIEW_2026-10-26.md)。
