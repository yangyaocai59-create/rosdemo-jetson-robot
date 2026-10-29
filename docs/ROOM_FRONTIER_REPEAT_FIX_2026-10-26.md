# 原地反复报告到达：0.2.4修正记录

会话 `~/rosdemo_room_sessions/room_20261026_143238` 已成功启动Nav2并行驶。
148次goal_reached中，同一目标(3.475,-0.662)m被报告到达107次。
重复路径约0.0856m，最终停车估计距目标0.07079m、航向差约0.063rad，
位于实际Nav2到达容差0.10m/0.15rad内。探索成功后没有记住已到达视点，
于是下一轮又选择同一个最近目标。底盘IDLE、故障NONE、请求速度0。

已调用一次auto_mapping/pause，返回成功，随后保存map_003及四文件hash。
结果PAUSED、saved=true、mapping_complete=false，当前程序已停止。
尝试发SIGINT前原launch PID已不存在，因此未实际发出该信号。
没有清故障、重新校准、读取活动rosbag数据库或追加实车运动。

## 改动

- 按会话Nav2实际到达容差，跳过当前位置已满足的候选。
- 记住成功到达的实际导航视点，20cm/0.25rad邻域内的栅格变化不会触发重复访问；
  不同位置或明显不同朝向仍可选。长路径分段只记住实际中间点，不误记最终远处前沿。
- 访问记忆与失败重试分开；原始前沿仍存在时，不据此宣称建图完成。
  对应前沿连续三次分析消失后，退休视点记录。
- 检查点保存视点记录、续建恢复，兼容旧检查点无此字段的情况。
- 日志增加已访问视点数和候选筛选数。原安全门控、留距、速度、完成与返航逻辑不变。
- rosdemo_auto_mapping版本0.2.3→0.2.4；未修改或烧录固件。

## 一轮验证

本机colcon编译成功。一次pytest运行49项通过（2.58秒）：

```bash
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
colcon build --packages-select rosdemo_auto_mapping --symlink-install
source install/setup.bash
/usr/bin/python3 -m pytest src/rosdemo_auto_mapping/test/test_core.py src/rosdemo_auto_mapping/test/test_action_race.py src/rosdemo_auto_mapping/test/test_cli.py src/rosdemo_auto_mapping/test/test_saved_localization.py -q
```

同一轮用本次保存的26个候选和停车估计复算：跳过旧目标，剩余25个候选，
下一候选约0.7371m远。仅验证选择逻辑，未执行新的路径规划或实车动作。
此前临时实时快照在5秒内未收到/map，已放弃，没有用失败快照做传感器验收。
复算依据是已保存任务结果。证据位于
`logs/development/frontier_repeat_20261026/{analysis.json,original_result.json,selection_replay.json,check.log}`。

## 用户继续命令（Jetson端）

仅当小车仍保持上述停车位置与朝向、现场条件具备时执行，本次未代为启动：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run \
  --config ~/rosdemo_room_sessions/room_20261026_143238/room.yaml \
  --resume ~/rosdemo_room_sessions/room_20261026_143238/latest_saved.json \
  --same-pose --real
```

保留本次地图、原起点和返航目标，创建新的续建会话和本轮时间预算。
若已搬动，需暂停launch并使用正确初值重新定位，不能same-pose直接自动运行。
后续离线验证按用户要求每次只跑一轮，不重复多轮。
