# 静止主栈关停补查及固定操作入口（2026-10-26）

## 本轮结论

真实STM32/雷达及SLAM/EKF/Nav2主栈在独立域95、localhost-only启动，
任务全程PAUSED，自动速度输出为preview。未发送导航/控制目标，/cmd_vel发布者0，
四轮反馈始终0。没有改固件、校准或清故障，没有删除旧地图。
测试会话放在日志目录，正式latest_session和已完成地图元数据保持不变。

Nav2五节点active后，向专用进程组发送SIGINT：
生命周期SHUTDOWN确认、导航退出0，约**1.766秒**收尾，
无SIGTERM升级、无SIGKILL；录制Writing remaining messages/Recording stopped，metadata落盘。
启动的11个ROS launch进程中9个报告clean exit，2个Python辅助进程重复收到SIGINT后以-2结束。
因此**原始整轮不能写成11/11零退出通过**。原始result.json与runtime.log保留失败结论。

## 两个辅助进程修正

非交互launch会主动转发SIGINT，进程组同时收到中断时可能形成重复信号；
nav2_startup_guard与c1_supervisor此前没有像其他辅助进程那样保护finally清理。
修正：进入finally后忽略后续SIGINT，让客户端、节点及已拥有的雷达驱动子进程完成原清理路径。
没有修改扫描转发、频率、串口、恢复时限、门控、生命周期启动判定或任何运动参数。

当前版本：rosdemo_navigation 0.1.4、rosdemo_lidar 0.1.1；rosdemo_auto_mapping保持0.2.8。
Jetson本机colcon编译成功。

只针对这两个失败路径各补查一次：使用实际ROS节点和main入口，在清理开始后人为延迟0.4秒，
确保第二次SIGINT落在实际清理路径内。两个进程均完成清理、退出0。
雷达使用明确不存在的by-id路径，未访问真实USB、未启动官方驱动；启动守护无Nav2服务，
没有重跑真实Nav2启动、已通过的主栈检查或58项回归。
原测试9/11正常与辅助进程2/2专项通过分开记录，不能拼成同一轮11/11通过。
修正后的整栈组合，留在下一次新房间任务结束时自然确认，不另开一轮重复测试。

## 操作与环境变化

固定操作说明：[AUTO_MAPPING_QUICKSTART.md](AUTO_MAPPING_QUICKSTART.md)，
覆盖整房、矩形、PC RViz、状态、暂停/继续、提前返航、原地结束、保存和独立定位。
特别区分return-home（保存并返航）与finish（原地保存部分结果，不返航）。

用户已确认搬到另一间陌生房间、门关闭、设备和现场看护条件具备。
旧地图仍保留，但旧same-pose假设已经失效；下一次需新地图，整房模式由用户执行：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --mode room --real
```

不代为执行真实自动建图命令。默认速度0.15m/s、0.40rad/s；探索最多600秒、
返航另最多180秒，达到完成条件则提前返回。不会沿用上一轮矩形或旧图定位。

## 证据

`logs/acceptance/room_shutdown_20261026/`：

- check_shutdown.py：一次真实传感器、暂停/preview完整主栈检查。
- session/runtime.log、rosbag/metadata.yaml：完整关停日志与落盘录制。
- result.json：原始整轮结果，保留两个辅助进程-2导致的失败。
- helper_correction/：两个真实入口重复SIGINT专项、源码、日志与结果。
- summary.json：最终分项结论、版本和source hash，以及用户确认的新房间准备状态。

当前所有测试/机器人进程均已退出，锁已释放。未自动开始新房间任务。
之前建图与独立重载通过记录：[DOOR_RECTANGLE_COMPLETED_ACCEPTANCE_2026-10-26.md](DOOR_RECTANGLE_COMPLETED_ACCEPTANCE_2026-10-26.md)。


## 后续现场完整收尾确认

room_20261026_164611因无安全起步路线终止为PARTIAL，没有探索行驶。
在该现场会话结束时，修正后11个进程全部clean exit，Nav2关闭确认及0退出，
录制落盘、无升级/强杀；完整组合关停本次通过。只补齐退出结论，不将该会话写为建图通过。
[新房间排查及证据](NEW_ROOM_UNKNOWN_START_REVIEW_2026-10-26.md)。
