# 房间自动建图一直不动：Nav2 启动排查（2026-10-26）

## 实际问题

用户清空旧地图后自行执行 `room_mapping.sh run --mode room --real`。
会话：`/home/jetson/rosdemo_room_sessions/room_20261026_141428/`。
用户随后Ctrl+C结束；本次排查没有重新启动实车或发送目标。

`runtime.log:175`：velocity_smoother 已收到 configure，但发送
`/velocity_smoother/change_state` 响应超时，日志明确说明客户端收不到响应。
生命周期管理器停在该步骤，后续 controller/planner/BT 没有全部就绪。
任务60秒后因 `Nav2 action cancellation service not ready` 进入FAULT。
`result.json` 的 start_pose=null、elapsed_s=0、saved=false，没有进入探索或返航。

底盘STATUS为IDLE，flags=0x0150、故障NONE、CRC正常，请求速度与四轮反馈为0。
本次不动是导航启动失败；没有依据把它当作底盘锁定或调用clear_fault。

底层现象与Fast DDS服务请求/响应端点发现竞争一致；此次没有传输抓包，
不把具体内部竞争过程写成已实测结论。官方原始材料：
[rmw_fastrtps #842](https://github.com/ros2/rmw_fastrtps/issues/842)、
[部署版本6.2.10的响应处理](https://raw.githubusercontent.com/ros2/rmw_fastrtps/6.2.10/rmw_fastrtps_shared_cpp/src/rmw_response.cpp)、
[Humble生命周期管理器实现](https://api.nav2.org/nav2-humble/html/lifecycle__manager_8cpp_source.html)。

## 改动

rosdemo_navigation 0.1.0 → 0.1.1：

- lifecycle manager autostart=false；先创建持久服务客户端。
- 启动守护等待manager及5个节点的 get_state/change_state服务，随后等待3秒双向发现。
- 核对节点初始unconfigured，只调用一次manager STARTUP。
- 核对5个节点active、manager is_active=true，才记录NAV2_STARTUP_READY。
- 确认后才建立 `/navigation/startup_ready` 服务，并保持守护进程运行；
  独立探索监督器在正式bringup中必须先看到该启动确认，才可允许任务启用。
  它是启动确认，不替代运行中原有的传感器、TF、底盘和心跳检查。
- 总等待35秒；超时、拒绝或状态异常，记录具体原因并结束整个启动。
- 不重试模糊的状态转换，避免“转换完成但响应丢失”时再次转换；不自动恢复运动。
- 原输出顺序、传感器/TF/STATUS新鲜度、安全停车区、0.15m/s和0.40rad/s上限不变。
- 未修改或烧录固件，没有清故障、校准或恢复旧地图。

房间任务原有60秒输入启动门控仍保留。Nav2在整栈启动后约16秒开始，
正常情况下本次隔离检查约7秒就绪；不能据此承诺上电瞬间运动。

## 本机验证

Humble nav2_lifecycle_manager 1.1.20、rmw_fastrtps_cpp/shared_cpp 6.2.10、
Fast DDS 2.6.12。使用本机源码重新编译，不替换系统Nav2二进制：

```bash
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
colcon build --packages-select rosdemo_navigation rosdemo_exploration --symlink-install
source install/setup.bash
export ROS_DOMAIN_ID=94 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export FASTRTPS_DEFAULT_PROFILES_FILE="$PWD/src/rosdemo_navigation/config/fastdds_udp.xml"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
export ROOM_TEST_OUTPUT="$PWD/logs/development/nav2_startup_20261026"
export ROOM_TEST_NAV_PARAMS="$HOME/rosdemo_room_sessions/room_20261026_141428/nav2.yaml"
/usr/bin/python3 src/rosdemo_navigation/test/integration_startup.py
```

fixture发布合成地图/TF/激光/odom，运行真实5个Nav2节点、manager、启动守护与
激光速度守护；enable_motion=false。没有底盘驱动、雷达驱动或运动目标。
复用故障会话的Nav2参数，传输环境与正式运行相同。

| 检查 | 结果 |
| --- | --- |
| 正常启动1 | 6.699秒，5/5 active，取消目标服务与启动确认服务存在 |
| 正常启动2 | 6.887秒，5/5 active，取消目标服务与启动确认服务存在 |
| 正常启动3 | 7.018秒，5/5 active，取消目标服务与启动确认服务存在 |
| 无效规划器插件，故意触发配置拒绝 | 5.723秒内报告失败，整栈退出，没有自动重试 |
| 缺少全部服务，守护等待上限设为10秒 | 11.142秒进程非零退出，STARTUP请求次数0 |
| 监督器启动门控 | 确认服务不存在时拒绝就绪，正常启动后才解除等待 |
| 全部检查实际/cmd_vel发布者 | 0 |
| 全部检查非零预览速度 | 0 |

另运行 `source install/setup.bash; /usr/bin/python3 src/rosdemo_exploration/test/smoke_exploration.py`
（脚本内部独立域87、假底盘/Nav2），六项回归通过：暂停启动不发目标、
启用/取消后不自行重启、限时暂停、雷达过期暂停、底盘故障暂停、故障未清时拒绝再启用。
输出保存在 `supervisor_regression.log`。未为本次启动修正放宽任何既有停止门控。

日志与机器可读结果：`logs/development/nav2_startup_20261026/`。
原故障会话保留，不把失败写成建图通过。合成图只在隔离域内发布，没有写入
rosdemo_maps或恢复任何旧地图。三次检查降低了发现竞争影响的风险，不能代替
所有冷启动组合的长期可靠性验收；此次改动后的真实自动建图尚待用户执行。

## 用户下一步命令（Jetson端）

确认设备与现场条件后，只启动一份：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --mode room --real
```

新会话从零建图，不加载失败会话；看到NAV2_STARTUP_READY后仍会核对底盘、
传感器、TF与安全规划输入。若继续FAULT，应保留该次runtime.log定位，
不要靠重复启动底盘、清锁或自动重试绕过。
