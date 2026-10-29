# 最新收尾检查点：2026-10-26 自动建图0.2.9

自动探索/保存/返航/停车流程通过，map_003独立静止重载定位通过；覆盖PARTIAL（3处未知前沿），不可宣称整房无盲区。
已正常停止建图和定位节点、完整关闭两份rosbag，小车未追加行驶。
最后地图：/home/jetson/rosdemo_room_sessions/room_20261026_174551/latest_saved.json。
新建任务：`bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real`。
仅位置朝向未变才可`localize --same-pose`。若搬到陌生房间，新建任务从零建图。
固定PC/Jetson命令与停止流程：docs/AUTO_MAPPING_QUICKSTART.md。
新默认：无目标15秒；矩形外1米通行缓冲；最外侧规划余量0.50米；0.15m/s和0.40rad/s；硬件/传感器安全门控保留。
摄像头未接入。无需围绕剩余遮挡盲区重复测试。

---
以下为先前历史记录，以以上最新收尾为准。

# 当前状态：新房间未起步，已定位未知带原因并完成关停

日期2026-10-26。用户实际启动矩形前6m/左1m/右9m，非整房模式。
会话room_20261026_164611，最终PARTIAL，约36.70秒，无探索目标、无实际行驶。
map_002四文件保存/hash通过。return_state=SUCCEEDED仅表示仍在起始位置并停稳，
不能写成实际行驶返航或新房间建图通过。
[本轮排查](NEW_ROOM_UNKNOWN_START_REVIEW_2026-10-26.md)。

## 起步原因与纸板对照

原始地图起点自由留距0.30m，右后约0.325m有unknown格；最近已识别占用格约0.726m。
原安全要求约0.485m，因此start_safe=false，没有发送导航目标。底盘无故障，四轮0。
右后约-104°回波存在连续inf，用户确认该方向玻璃或深色表面、窗口无遮挡。
放纸板后方向有效回波从基线单帧30%提升到56帧平均98.08%，原始自由留距增至0.75m。
没有刷白未知格或减小安全留距。此对照支持缺回波导致灰色带，不把所有inf当自由。
对照期间map估计位置变为约(-0.331,-0.002)m，原因未单独确认；
不能在该旧角点会话续行，下一轮使用当前物理位置新建地图、新原点。

## 整栈关停已在本次现场收尾通过

11个启动进程全部clean exit，Nav2 SHUTDOWN确认、退出0、Recording stopped及metadata，
无升级/强杀，锁释放。navigation 0.1.4、lidar 0.1.1、auto_mapping 0.2.8。
当前所有机器人程序停止，没有替用户启动下一轮。
旧关停失败及专项修正记录仍保留，不改写历史。

## 用户要继续时

纸板先保留，供电/线缆/看护条件具备、PC遥控退出，在Jetson终端执行：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

从当前点及初始车头作(0,0)，前6m、左1m、右9m。最高0.15m/s、0.40rad/s，
探索最多10分钟，提前完成即返航；返航另最多3分钟，门控不变。
已搬到另一间陌生房间，旧成功地图same-pose假设失效，不加载旧图恢复运动。

PC桌面本地终端（不是Jetson/SSH，只开一份）：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

[固定操作说明](AUTO_MAPPING_QUICKSTART.md)：整房另用run --mode room --real，
与矩形择一，不能同时运行。控制命令pause/start/return-home/finish/status/saved按说明使用。
正常保存且停车后在原启动终端Ctrl+C；工具必须核实后通知整个相关前台进程组。

## 保留成果

room_20261026_160800：DONE、自动建图与实际返航成功，约290.50秒；
map_003四文件hash与原位独立静止重载定位通过，用户确认正常、无碰撞、显示对齐。
[验收](DOOR_RECTANGLE_COMPLETED_ACCEPTANCE_2026-10-26.md)。
本次新房间问题不改写旧成果。地图/录制/排查数据保留，不自动删除。
不修改或烧录固件，不自动清锁/校准，不进入摄像头。
自动建图命令由用户执行，不代为开始实车运动；离线检查只一轮，不重复已通过项。
