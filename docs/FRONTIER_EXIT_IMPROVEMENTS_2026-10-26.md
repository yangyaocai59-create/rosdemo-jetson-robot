# 剩余前沿与导航退出改进记录

记录日期：2026-10-26。会话文件名保留原名；本记录不新增实车任务。
版本：rosdemo_auto_mapping 0.2.7、rosdemo_navigation 0.1.3；ROS 2 Humble，Nav2 1.1.20。

## 结论及验收边界

已修正前沿候选过早耗尽，并为导航容器增加受控退出。Jetson 本机编译完成。
保存地图回放中，三处剩余前沿均找到新视点，真实 Nav2 规划成功，独立路径检查通过。
正常退出专项修正后，生命周期 SHUTDOWN 确认成功，容器及 launch 退出码0，约2.74秒，
无SIGKILL、无遗留机器人进程。

本轮没有启动真实底盘、雷达、SLAM或自动建图任务，没有发送车辆运动目标，没有改固件、
校准或清故障。原实车 room_20261026_152914 的 PARTIAL、返航成功结果不改写；
完整实车建图、这些新视点的实际观测效果及本轮地图独立重载定位仍未验收。
旧图/本轮保存地图均未删除或改写。

## 三处前沿为何没有继续

读取已经结束且metadata落盘的rosbag，取触发部分结果前的最后/map、TF位姿及访问记录；
未访问录制中的SQLite。快照位姿约(4.078,-0.475,0.621rad)，坐标为该会话map坐标。
原bag没有录制global_costmap，因此原始几何核对不能冒充当时实时代价地图。

旧候选只搜索距前沿不超过0.8m的观察带：

| 前沿中心 x,y（m） | 原因 |
| --- | --- |
| 5.127,0.044 | 带内最大已知自由留距约0.474m，低于要求约0.485m，没有安全候选 |
| 4.785,0.166 | 先选最近视点，再做访问过滤；最近点已访问，使其他位置没有参与选择 |
| 5.427,0.525 | 带内最大留距约0.224m，没有安全候选 |

实际不是“全房间已经没有未知区域”。原程序维持PARTIAL并返航，完成判定没有被放宽。

## 候选选择改动

- 先排除当前已满足到达容差的视点，以及已访问的位置/朝向，再在同一前沿的其他位置中选择。
- 默认frontier_max_standoff_m=1.50m，先考虑原0.8m观察带；无可用视点时才扩展到1.5m。
- 新增已知自由格视线检查：观察点至所面向前沿之间不得穿过未知格或占用格。
- 仍要求候选与路径可达、已知自由、符合代价地图与车体边界；障碍留距仍为0.45m加栅格裕量。
- 原0.15m/s、0.40rad/s上限、停止区、传感器/TF/STATUS时效门控、返航与PARTIAL完成逻辑不变。
- 日志增加各前沿的安全/可见/未访问视点数及拒绝原因，便于以后区分真实不可达和筛选耗尽。

回放使用保存的原始栅格和位姿，重新生成实际Nav2代价地图；以合成空扫描维持输入，
不重现当时动态障碍或DDS时序，仅用于静态规划验证。没有发送NavigateToPose/FollowPath。

| 前沿中心（m） | 新观察点（m） | 观察距离（m） | Nav2路径长（m） | 结果 |
| --- | --- | --- | --- | --- |
| 4.785,0.166 | 4.402,-1.006 | 1.107 | 0.921 | SUCCEEDED，独立留距/边界检查通过 |
| 5.127,0.044 | 4.752,-1.056 | 1.107 | 1.338 | SUCCEEDED，独立留距/边界检查通过 |
| 5.427,0.525 | 5.202,-1.056 | 1.451 | 1.838 | SUCCEEDED，独立留距/边界检查通过 |

一次前沿分析约35ms。真实/cmd_vel发布者0，非零预览指令0。
未知区域是否能被新视点实际消除，必须以后由实车观察确认；不能凭规划成功宣称建图完成。

## 导航退出：失败及修正均保留

第一次合并检查：58项通过、三条路径通过；退出时已成功完成所有Nav2生命周期关闭，
但在后续C++组件析构阶段进程崩溃（-11），因此首次整轮不记为全通过。
旧Humble隔离组件管理器还存在等待已停止执行器重新is_spinning的收尾风险。

最终方案使用标准隔离组件管理器加载官方组件，不自行修改Nav2算法：

1. 拦截SIGINT/SIGTERM，在ROS上下文仍可用时请求一次生命周期SHUTDOWN。
2. 先停止输出、deactivate/cleanup/finalize各节点、关闭bond，再执行ROS上下文shutdown。
3. 专用导航进程完成上述步骤后以退出码结束；刻意不执行第三方组件析构/dlclose，
   组件内存和线程资源由操作系统在进程退出时回收。这不是完整C++析构验收，也不是SIGKILL。
4. 生命周期请求失败仍返回非零；清理最多12秒，超时以124退出，外层launch另有有限等待，
   不自动重新启用运动。地图/录制不在本容器中，仍由各自进程正常写盘收尾。

只补查失败的退出步骤，没有重跑已通过的58项或三条路径：
启动后Ctrl+C，日志确认SHUTDOWN_ACKNOWLEDGED及ORDERLY_PROCESS_EXIT code=0；
launch和容器均0退出，约2.740秒。未出现SIGKILL或超时升级。

参考本机安装头文件：
`/opt/ros/humble/include/rclcpp_components/rclcpp_components/component_manager_isolated.hpp`，
以及[官方Nav2生命周期管理器](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_lifecycle_manager/src/lifecycle_manager.cpp)
的SHUTDOWN顺序。本记录中的崩溃阶段来自本机日志，不把尚无堆栈的析构崩溃归因于某一具体插件。

## 命令与证据

编译：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
colcon build --packages-select rosdemo_navigation rosdemo_auto_mapping --symlink-install
```

一轮Python回归：

```bash
source install/setup.bash
/usr/bin/python3 -m pytest -q src/rosdemo_auto_mapping/test/test_core.py src/rosdemo_auto_mapping/test/test_action_race.py src/rosdemo_auto_mapping/test/test_cli.py src/rosdemo_auto_mapping/test/test_saved_localization.py
```

结果58 passed，2.76秒。隔离Nav2检查使用ROS_DOMAIN_ID=94、ROS_LOCALHOST_ONLY=1、
原会话nav2.yaml，运行src/rosdemo_navigation/test/integration_startup.py。
第二次只针对退出失败修正，设置ROOM_TEST_SHUTDOWN_ONLY=1，未重复规划回放。
测试环境变量路径在本目录日志和对应测试源码入口中明确，不能在域0拿真实底盘做该离线检查。

证据目录：`logs/development/frontier_exit_review_20261026/`：

- snapshot.json / stop_map.npz：部分结果触发前的快照。
- frontier_geometry.json / extended_view_analysis.json：原始栅格几何分析，不是原实时costmap。
- validation/unit_checks.log：58项回归，一次。
- validation/frontier_replay.json：三条真实Nav2路径和独立检查，一次。
- validation/composed_startup_once.log：首次退出失败，保留原始日志。
- validation/validation_status.json：分项结果，明确首轮退出失败及后续专项结果。
- shutdown_correction/result.json及composed_startup_once.log：退出专项补查。
- source_sha256.json：最终实现源码hash。

## 下次由用户运行

本轮没有替用户启动以下命令。确认门口为新起点、初始方向正确，线缆/现场条件具备且遥控退出后，
仅在Jetson终端运行，仍从空白地图开始，不加载旧会话：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

PC桌面本地终端（不是Jetson/SSH），只开一份：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

不要把保存成功、静态规划成功或受控退出通过，写成完整建图/动态行人避障/独立重载定位全部通过。
