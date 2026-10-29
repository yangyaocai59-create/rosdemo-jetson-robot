# 门口6×10m任务结果：部分建图、返航成功

会话：`~/rosdemo_room_sessions/room_20261026_152914`。
执行命令：`bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real`。
新地图、门口为初始原点，ROS范围[0,6,-9,1]，速度上限0.15m/s、0.40rad/s。
运行rosdemo_auto_mapping 0.2.6与rosdemo_navigation 0.1.2组件启动方式。

## 结果分项

| 项目 | 结论 |
| --- | --- |
| 实际Nav2启动 | 5/5 active，未出现本次启动服务失败 |
| 自动行驶探索 | 本轮执行，6次探索目标到达，随后停止选择目标 |
| 完整建图 | 未通过；mapping_complete=false、最终PARTIAL |
| 提前停止原因 | unreachable_or_persistently_blocked，持续45秒无可用候选 |
| 返回原起点与朝向 | SUCCEEDED，软件确认原点附近位姿和新鲜四轮零速 |
| 现场观察 | 用户确认返航停车正常、无碰撞、PC地图与激光对齐 |
| 地图保存 | map_002四文件存在、hash均符合保存元数据 |
| 独立重载定位 | 本轮尚未执行，不能记为通过 |
| 退出收尾 | 已退出且无残留，但Nav2容器需SIGKILL，正常退出仍需改善 |

任务自启用至最终保存约207.1秒（3分27秒），不是运行满10分钟。
返航保存估计位置[-0.070866,-0.005612]m、yaw=0.004225rad，
与初始估计相比距离约7.11cm、航向约0.224°；这是定位估计，不是外部实测精度。

## 尚有前沿未确认

最后一次探索分析（返航前）有3个显著未知前沿：2个没有安全候选；
另1个候选对应已访问视点，被去重逻辑跳过。没有失败目标重试行。
45秒持续无可用候选后，正确保留PARTIAL并返航，不能把未知部分自动判为已完成。
这些数字不是返航后地图的新一次分析，需后续核对是否为墙角遮挡、边界或候选生成限制。

当时按允许车体中心区域统计已知面积约49.87m²、自由面积49.22m²。
该统计含边界留距，不等同于60m²矩形的覆盖率，不能简单相除作精确验收。

## 保存位置

最终地图前缀：`~/rosdemo_room_sessions/room_20261026_152914/map_002`：

- .yaml：125字节
- .pgm：65,285字节
- .posegraph：17,544,693字节
- .data：5,640,539字节

最新元数据：同目录latest_saved.json与`~/rosdemo_checkpoints/latest_room_mapping.json`。
四文件hash已核对，地图与现场反馈已保留。机器可读验收在
`logs/acceptance/door_rectangle_20261026/acceptance.json`。

## 退出观察

确认最终PARTIAL/saved及现场停车后，向这份launch发SIGINT正常收尾。
退出中生命周期组件发生状态转换冲突，容器未及时结束，launch最终升级SIGKILL；
底盘、EKF、SLAM、录制与任务管理器随后报告clean exit，录制明确Recording stopped，
metadata.yaml已生成。无残留机器人进程，launch.lock已释放。
因此只确认“已收尾、数据保留、无残留”，不宣称所有进程优雅退出通过。
没有为收尾重新启动实车，没有重新清故障、校准或修改固件，也没有进行新一轮离线测试。

下一步先只读核对剩余前沿与正常退出；不自动重跑整场，不进入摄像头开发。
