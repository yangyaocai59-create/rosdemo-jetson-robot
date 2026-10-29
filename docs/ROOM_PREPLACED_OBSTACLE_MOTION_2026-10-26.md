# 预放纸箱场景：自动探索与返航实车记录

日期：2026-10-26。**本轮限定场景通过：实际扫描识别预放纸箱，生产自动建图程序完成短时探索、失败目标切换、返航停车；用户确认无碰撞、运动正常、RViz地图激光对齐。** 不是动态行人穿行验收，也不是本次测试图的完整建图或重载定位验收。

## 试验设置

- 独立会话：`~/rosdemo_room_sessions/obstacle_room_20261026_bounded/`，从当前位置建立新测试图；原完整验收地图文件保留。
- 原范围：车头前方6m、右方9m，即ROS新图x∈[0,6]、y∈[-9,0]。沿用角点局部出入补丁和车体边界检查。
- 软件：rosdemo_auto_mapping 0.2.2；固件仍为用户确认的0.19.1，未修改/烧录。
- 使用已有room_mapper唯一目标源，既有独立supervisor、USB/校准/TF/扫描/里程计门控保留。没有直接向/cmd_vel注入诊断指令。
- 指令上限0.15m/s、0.40rad/s；探索上限30秒，返航上限180秒。30秒上限是本轮短测试设置，正式默认探索仍600秒。
- 已验收的规划45cm障碍留距、全局50cm规划半径、局部真实轮廓和CollisionMonitor停车区保持。
- 用户将宽约30–40cm纸箱放在前方约1m并覆盖扫描高度，人员离开后才启动。启用前扫描实际前方最近约1.086m，有24个近前方目标点，停车区点数0。

## 实际命令（Jetson端）

本次先执行暂停启动，用户确认新图、障碍及现场条件后，由记录脚本调用一次`/auto_mapping/start`。以下launch命令本身不行驶；start会实际行驶，需现场准备和看护。

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh launch \
  --forward 6 --right 9 --minutes 0.5 --real \
  --name obstacle_room_20261026_bounded
# 用户确认之后：
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh start
```

会话名已经存在，不能原样重复使用。实际本轮启动调用与订阅记录由诊断目录中的`run_bounded_room_trial.py`执行，该脚本不发布速度，额外设置255秒总观察截止及超时暂停。

## 结果

| 项目 | 实测结果 |
|---|---|
| 启用到首次轮速反馈 | 1.198秒 |
| 实际命令最大值 | 0.15m/s、0.40rad/s |
| 轮式里程累计估计 | 5.165m |
| 首条通过检查的探索路径 | 1.666m，向右前方；完成该目标 |
| 探索期间目标切换 | 1次，第二个目标在周期全局重规划时不可达，任务冷却记录并选择另一前沿 |
| 到时行为 | 取消当前探索目标、停车保存，开始返航 |
| 返航路径 | 经角点中间点，约1.663m及0.807m两段检查路径 |
| 原起点位置/朝向误差估计 | 约5.92cm、1.73°，不是外部精度真值 |
| 返航状态 | SUCCEEDED，原起点附近及原朝向通过软件核对 |
| 最终速度与轮速 | /cmd_vel=(0,0)，四轮=(0,0,0,0) |
| 输入频率 | /odom约49.95Hz，/scan约10.01Hz，轮反馈约20.00Hz |
| 用户现场确认 | 绕行、返航、停车正常，无碰撞，地图激光对齐 |

最终状态为**PARTIAL**，`mapping_complete=false`，`mapping_finish_reason=exploration_time_limit`。这是30秒人为截断的测试图，不能称为整间房已完整探索。返航成功与地图完整程度是两个独立结果。

第二个目标的规划器报告无法创建路径，随后任务继续选择新目标；没有触发底盘故障。未证实是纸箱导致该次重规划失败，不能将它自动归因于纸箱。当前路径与纸箱分离、用户观察绕行正常，但本轮没有故意将移动障碍插入既定行驶路径，因此不能单凭这条轨迹证明动态避障、急停制动距离或行人跟踪能力。

## 保存与证据

- 本次测试图：`~/rosdemo_room_sessions/obstacle_room_20261026_bounded/map_002.yaml/.pgm/.posegraph/.data`，四文件hash检查通过。
- 原完整验收图：`~/rosdemo_room_sessions/box_9x6_20261026_clearance_retry/map_002.*`，四文件hash未改变；其原验收和独立静止重载结论不变。
- `latest_room_mapping.json`按现有保存规则指向本次最新**PARTIAL测试图**及新停车位姿。它不是“最新完整验收图”指针。当前same-pose只定位默认加载此测试图。
- 当前测试坐标与原完整图坐标不同。恢复原完整图需给出其地图坐标中的初始估计并在PC确认，不要直接复用测试图坐标。
- 诊断目录：`~/rosdemo_jetson_ws/logs/acceptance/temporary_obstacle_20261026/`。
- `real_trial.jsonl`、`real_trial_result.json`、`real_acceptance.json`、`real_onsite_feedback.json`、`real_start_precheck.json`记录命令/反馈/诊断、状态和用户反馈。
- `real_map_trajectory.json`与`real_route.png`保存估计路线及起步时纸箱回波位置；轨迹由记录TF组合得到，不是外部测量。
- 会话`events.jsonl`、`runtime.log`、参数/软件清单及rosbag保留。录制结束后才只读检查数据库，quick_check=ok。launch正常退出0，底盘/雷达/导航进程已停止。
- 首次记录脚本在发start前因统计时间字段冲突退出；任务事件确认零运动。已保留`real_precheck_timefield_error.*`，修正为单独的room_elapsed_s后才执行这次唯一运动任务；没有为此更改生产控制代码。

## 尚未覆盖

前一项[静止预览](ROOM_TEMPORARY_OBSTACLE_PREVIEW_2026-10-26.md)已验证纸板进入停车区时速度拦截、移走后输出恢复；该过程车轮不动。

本轮新增带预放障碍的生产探索与自动返航实车证据。**行驶中临时挡路后的自动恢复、实际行人穿行、陌生房间完整探索、窄通道，以及本次测试图的重载定位仍未验收。** 不因本次无碰撞而将以上项目标为通过。
