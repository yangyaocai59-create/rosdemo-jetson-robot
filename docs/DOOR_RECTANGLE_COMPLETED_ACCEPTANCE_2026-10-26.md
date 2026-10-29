# 门口自动建图与原位重载定位验收（2026-10-26）

会话：`~/rosdemo_room_sessions/room_20261026_160800`。
实际运行：rosdemo_auto_mapping 0.2.7、rosdemo_navigation 0.1.3，ROS 2 Humble、Nav2 1.1.20。
用户执行启动命令，程序从空白地图开始；没有修改固件、烧录、校准或清故障。

## 分项结论

| 项目 | 结果 |
| --- | --- |
| 本次限定范围自动建图 | **通过**：DONE，mapping_complete=true，显著前沿稳定归零，无未解决失败目标 |
| 返回原起点及朝向 | **通过**：SUCCEEDED，软件核对位姿与新鲜四轮零速 |
| 实车反馈 | 用户确认运动/转向/停车正常，无碰撞，PC地图与激光对齐 |
| 地图保存 | map_003四文件SHA256通过，独立重载后未改写 |
| 独立原位静止重载定位 | **通过**：地图/激光/位置/朝向正确，唯一EKF里程计，速度与轮速0 |
| 搬动后重定位或重载后运动 | 本轮未做，不能记为通过 |
| 全栈正常退出 | **尚未通过本次验收**：首次工具仅通知交互launch父进程，随后超时升级；原位重载停机日志又因tee被中断而截断，不能认定全部逐节点0退出 |
| 最终数据/进程状态 | 两份录制metadata均落盘，无残留机器人进程，锁已释放 |

这次通过的是本次限定区域建图返航，以及同一停车位的静止重载定位，
不是任意陌生房间、任何行人场景、全覆盖或长期精度保证。

## 范围、路线与误差

门口为新原点，初始车头为ROS +X；前方6m、左方1m、右方9m，范围[0,6,-9,1]。
车辆探索受该边界约束，雷达/SLAM仍可显示边界外的物体。
速度上限0.15m/s、0.40rad/s；探索最多600秒，返航另最多180秒。
原障碍规划留距、停车区、校准与输入时效门控均保留。

从任务启用至最终保存共**290.50秒（约4分50秒）**。
12个探索目标到达，随后2个返航航段；14条检查路径累计规划长度约
26.27m，这是规划长度之和，不是轮式里程计积分的实走距离。
中途180秒检查点保存后正常继续，最终回家保存为map_003。
各航段目标、坐标、规划长度见验收JSON的route及原events.jsonl。

完成原因：reachable_frontiers_exhausted_stable；显著前沿0、受阻前沿0、未解决失败目标0。
允许车体中心区域内已知面积约49.98m²、自由面积约49.23m²。
该区域有车体边界内缩，不能将49.98/60作为精确覆盖率；细小未知格或墙后遮挡不等于全部消失。

返回保存估计位置[-0.063850,-0.000805]m，距离初始估计约
**6.39cm**、航向差约**0.674°**。
这些是定位估计，没有外部距离/角度测量，不能作为绝对精度验收。

## 独立原位静止重载

用户确认停车且保持原位，使用新进程加载刚保存的map_003。
定位目录：`~/rosdemo_room_sessions/localization_runs/door_completed_20261026_160800`。
本模式底盘速度订阅隔离为/relocalization/cmd_vel_disabled，不启动Nav2或探索，不发送行驶目标。
原正式建图指针不被定位会话替换。用户确认地图/激光及模型位置、朝向正确。
原保存快照中的independent_reload_test_passed=false表示保存当时尚未测；后续通过单独写入验收JSON，不改写原快照。

一次约20.81秒采集：

- map 21帧，scan 191帧；scan约10.009Hz、odom约49.992Hz、IMU约100.053Hz。
- 190帧按原扫描时间匹配TF。观察器首帧早于自身缓存起点约48ms，出现1帧past extrapolation，
  保留原始记录；没有把它隐去，也不当作持续TF异常。
- 最大静止估计位置变化约2.814mm，航向变化约0.02172°，不外推为长期漂移性能。
- 四轮最大反馈速度0；/cmd_vel无发布者、无消息；底盘校准门控保留，驱动active。
- /odom仅rosdemo_ekf发布，/wheel/odometry由底盘发布，EKF融合IMU和轮速。
- 保存地图的四文件重载前后SHA256不变。

## 退出检查、日志修正与限制

工具首次用os.kill(launch_pid,SIGINT)只通知了交互式ROS launch父进程。
这与终端Ctrl+C通知整个前台进程组不同。本机Humble launch的execute_local.py第426–431行
使用`send_sigint = not due_to_sigint or context.noninteractive`，交互launch假定子进程已经收到了
终端中断，因此没有转发；其他节点5秒后SIGTERM退出，导航14秒后才收到SIGTERM，
随后剩余2秒不足以完成生命周期清理，最终SIGKILL。
地图早已保存，录制正常写出metadata；这不是运动中的传感器/底盘故障，但该次正常退出不能记为通过。

独立定位结束时向核对过的专用进程组发SIGINT，所有进程结束、录制metadata存在；
但原tee也收到SIGINT而先结束，runtime.log缺少末尾逐节点退出信息。
因此不宣称该定位栈所有节点退出码0，也不拿它代替Nav2主栈退出验收。

已将两个启动包装的日志命令改为tee -i，忽略tee自身SIGINT，持续接收ROS关停输出直到管道关闭。
软件版本升为0.2.8，本机编译成功；未改导航/运动逻辑或任何安全参数。
只做一次无硬件信号检查：从实际CLI和定位代码提取相同管道，向隔离进程组发SIGINT，
生产者完成清理、最终日志保留、管道退出0。没有重跑58项、三条路径或实车建图。
带该日志修正的真实全栈退出仍待下一次正常任务收尾确认。

以后停止前台任务，应在原Jetson启动终端Ctrl+C；工具停机需核对后通知整个相关进程组，
不能仅通知交互式launch父PID。不要对任意shell或未核实的进程组发送信号。

## 数据与命令

最终地图前缀：`~/rosdemo_room_sessions/room_20261026_160800/map_003`。

| 文件 | 字节 |
| --- | ---: |
| yaml | 125 |
| pgm | 65,285 |
| posegraph | 24,209,515 |
| data | 7,805,179 |

同目录保存配置、版本指纹、events/result/latest_saved、runtime和已结束的rosbag。
验收证据：`~/rosdemo_jetson_ws/logs/acceptance/door_rectangle_completed_20261026/`，
含acceptance.json、reload_summary.json、reload_runtime.json、reload_observer原始数据、
log_pipe_check一次信号检查、最终source hash及定位启动信息。

下次仅恢复此地图原位定位（保存后未移动车体时），在Jetson终端：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize \
  --saved ~/rosdemo_room_sessions/room_20261026_160800/latest_saved.json --same-pose
```

若搬动过不能沿用same-pose，需新初值及PC确认。去陌生房间从零建图则由用户执行：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

以上两种模式不能同时运行。PC桌面本地终端：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

当前两套程序都已停止；若RViz仍开着，保留画面不代表还在实时定位。
未删除历史会话/当前地图，未进入摄像头开发。
