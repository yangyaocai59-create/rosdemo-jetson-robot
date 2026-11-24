# 自动建图固定操作说明

当前固定入口：`~/rosdemo_jetson_ws/tools/room_mapping.sh`。
Jetson负责底盘、雷达、定位、建图与探索；PC只运行RViz。以下命令区分执行端。

**P2 候选版变更：**常用的 `run ... --real` 现在先提交给已启动的任务网页管理器，命令返回后任务在后台继续；关闭命令终端或按 Ctrl+C 不会取消任务。请在网页查看进度和取消，或用 `bash ~/rosdemo_jetson_ws/tools/runtime.sh task cancel --task-id 任务ID` 请求取消，并继续确认停车。下文独立 `launch/start/pause/finish/return-home` 属于旧维护入口，不与网页任务混用。新入口尚未进行实车回归。

## 1. PC：打开可视化

仅在PC桌面本地终端执行，不在Jetson/SSH中执行；关闭旧RViz，只开一份。
首次使用或需要更新配置时，在PC执行：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_auto_mapping/rviz/room_mapping.rviz ~/rosdemo_rviz/
```

日常打开的固定命令：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

RViz不会启动机器人。Jetson程序停止后，RViz可能保留最后画面，不能据此认为仍在定位。

## 2. Jetson：从零探索整间陌生房间

将小车放在本轮起点，周围与线缆留足空间，关门限定房间，退出遥控并现场看护。
仅在Jetson终端（本机或SSH）执行：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --mode room --real
```

**输入就绪后会自动行驶。**每次新建独立会话及空白地图，不加载旧图，不删除已有成果。
当前停车点与初始车头作为本轮原点/朝向，同时记录为返航目标。
先等待底盘/雷达、TF、地图与Nav2就绪，至少3帧新地图和连续健康窗口，不是启动瞬间就运动。
若停在起点，先用status看等待原因，不要重复启动另一套驱动。

整房模式沿可达的未知前沿探索，没有固定9×6m尺寸。关门用于限定连通空间，开门时可能进入门外。
独立紧急旅行包络默认距原点各方向50m，属于保护上限，不代表要把100×100m全部建完。

默认探索最多10分钟，提前完成即返航；返航另最多3分钟。初始化、停车保存另需时间，
不是墙钟到13分钟就能直接断电。最高直线0.15m/s、转向0.40rad/s，靠近障碍/目标会降速。
如确需把探索上限改为15分钟，只在启动命令末尾加`--minutes 15`。

探索收尾：没有剩余显著未知前沿时，稳定确认12秒后保存并返航；仍有未知前沿但连续15秒没有可用探索目标时，保存为“部分完成”并返航。
15秒是等待阈值，下一次前沿分析时检查，不代表15秒内已开动或已回到起点；停车确认、保存和返航另需时间。
默认值位于`src/rosdemo_auto_mapping/config/room.yaml`的`blocked_timeout_s: 15.0`，下次新建任务生效，已有会话不变。

## 3. Jetson：改为可调矩形

与整房命令二选一。以新的起点为(0,0)，初始车头前6m、左1m、右9m：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

矩形为6×10m，ROS边界[0,6,-9,1]：x向前、y向左。车转弯后，边界仍固定在最初方向，
不会跟随车头旋转。改这三个数即可控制范围，--left省略时为0。
矩形外各方向允许最多1米通行缓冲，用于避障、转向和定位修正；绿点和探索面积仍按原矩形计算，不主动探索缓冲带。
例如前6、左1、右9，对应物理活动外边界为后1、前7、左2、右10米，车体中心还要扣除车体半径与安全余量。
规划路径额外距最外边界内缩50厘米；实时越界检查保留，未知区域、实体障碍和雷达断流不会因此放行。
缓冲带也必须是现场安全区域，不能用矩形边界代替楼梯/落差防护。
`config/room.yaml`中的`boundary_overrun_m: 1.0`、`planning_boundary_buffer_m: 0.50`控制上述设置；整房模式不扩大独立旅行包络。
旧会话保持原边界，恢复旧会话需使用它自己的`room.yaml`；新建任务使用新默认值。雷达地图仍可能显示范围以外的物体。

## 4. Jetson另一个终端：运行中的控制

| 用途 | 命令 |
| --- | --- |
| 查询当前状态/等待原因 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh status` |
| 暂停并保存检查点 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh pause` |
| 暂停后继续同一任务 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh start` |
| 提前结束探索并返回本轮原起点 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh return-home` |
| 原地结束并保存，不返航 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh finish` |
| 查看最后保存位置与校验信息 | `bash ~/rosdemo_jetson_ws/tools/room_mapping.sh saved` |

服务返回成功只表示请求已受理；返航/停车/保存仍需完成，再用status查看。
提前返航或finish可能得到PARTIAL，这是部分成果，不应改写为建图完成。
FAULT时先看原因与日志，不自动清故障或重新校准。

正常结束流程：在网页确认完成/返航、停车和保存 → 使用管理器切换到待机并确认组件退出 → 再关机。不要在保存时直接断电。

## 5. 保存结果及通过条件

会话位于`~/rosdemo_room_sessions/room_时间/`，包括配置、软件指纹、日志、rosbag和地图。
`latest_saved.json`指明最后地图前缀；地图包含yaml/pgm，续建/定位数据为posegraph/data。
最终保存前缀可能是map_002、map_003等，以元数据为准。

- DONE：满足建图完成条件，且启用的返航验证成功、保存完成。
- PARTIAL：时间到、受阻、提前结束或返航未完成等，已有地图仍会保留。
- FAULT：底盘/输入/停车核对/保存发生故障，检查具体原因。

建图完成依据是健康输入下显著前沿稳定消失、没有未解决目标，不承诺墙后遮挡和细缝100%可见。
建图通过与独立重载定位通过分开记录，不能只看保存成功。

## 6. Jetson：下次只重载保存地图，不行驶

仅在保存后小车未搬动/转动时：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize --same-pose
```

默认读取`~/rosdemo_checkpoints/latest_room_mapping.json`。要明确指定本轮已验收地图：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize \
  --saved ~/rosdemo_room_sessions/room_20261026_174551/latest_saved.json --same-pose
```

此模式不启动Nav2或探索，底盘速度输入隔离，仅做定位与PC观察。
若已经搬动，不能用same-pose；可用`--initial-pose X Y YAW`提供保存地图中的初值（米、弧度），
再在PC核对。若是另一间陌生房间，直接使用第2项从零建图，不沿用旧图/旧位置。
定位与建图不能同时运行。

## 记录

[当前0.2.9自动探索/返航与独立重载验收](ROOM_BOUNDARY_BUFFER_ACCEPTANCE_2026-10-26.md)。本轮覆盖为PARTIAL，独立重载定位通过。
完整陌生新房间及修正后整栈关停，按实际新任务结果继续记录，不用历史局部通过替代。
