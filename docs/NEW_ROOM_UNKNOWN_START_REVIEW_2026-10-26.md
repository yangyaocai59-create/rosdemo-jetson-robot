# 新房间起点未知带排查（2026-10-26）

会话：`~/rosdemo_room_sessions/room_20261026_164611`。
用户实际执行矩形命令：前6m、左1m、右9m；没有执行整房模式。
软件auto_mapping 0.2.8、navigation 0.1.4、lidar 0.1.1。

## 本轮不是完成建图

任务启动后Nav2 5/5 active、底盘IDLE/NONE、四轮零速，未发送任何导航路径/运动目标。
约36.70秒保存为PARTIAL，mapping_complete=false，原因为no_safe_start_route_or_no_motion。
return_state=SUCCEEDED仅表示已经在起始位置且静止，并未实际走过返航路线。
地图及图优化数据map_002四文件SHA256通过。既往建图成功记录不改写。

## 为什么旁边空着仍无法起步

用户反馈旁边地图没有变成白色，现场实际无物体；随后确认右后方扫描窗口无遮挡，
方向朝向玻璃或深色表面。只读实时数据：

- 起点原始地图单元为free，最近已识别占用格约0.726m远，位于车体左侧。
- 最近unknown格在右侧稍偏后约0.325m处，连续已知自由留距仅0.300m。
- 原候选/路径检查要求0.45m加栅格裕量，合约0.485m；该未知带使起点不在安全连通区。
- 即使前方有26个显著前沿，也不会发送起步目标，不是底盘故障或CRC错误。

取样扫描中，右后方约-104°方向存在一段连续inf回波。
本机官方sllidar驱动将没有有效距离的读数发布为inf；Karto及workspace快照渲染均跳过
inf/超范围读数，不据此射线清空未知区。因此实际空地仍可保留unknown。
源码参考：src/sllidar_ros2/src/sllidar_node.cpp、
src/slam_toolbox/lib/karto_sdk/include/karto_sdk/Karto.h的AddScan、
src/slam_toolbox/include/slam_toolbox/occupancy_snapshot.hpp的trace。

## 一次纸板对照

用户在右侧稍偏后放置朝向雷达的哑光纸板，覆盖扫描高度并退开，车辆不接收运动命令。
基线方向单帧有效率30%；对照采集56帧，方向有效率均值98.08%，
原始地图起点附近连续自由留距扩大到0.750m。
这支持“无有效回波留下未知带，导致安全检查拒绝起步”的解释；
没有单独区分玻璃、深色表面及入射角各自影响，不能据此宣称所有inf都是空闲。
未刷白未知格、未缩小留距、未更改传感器数据或安全门控。

对照时map估计位置由约(0.003,0.003)变为(-0.331,-0.002)m，
尚未单独区分现场挪动和扫描匹配修正。该位姿已超出旧角点起始补丁，
对照分析start_safe仍为false；不能宣称原任务已经恢复可达。
原任务本身已是PARTIAL终态，下一轮从当前物理位置新建地图/新原点，不使用旧位姿续行。

## 整栈关停本次通过

确认PARTIAL保存、底盘IDLE、请求速度0和四轮0后，核对前台进程组58830及
所含ROS launch会话路径，向整个相关组发送一次SIGINT。
11个启动进程全部报告clean exit；Nav2生命周期关闭确认、容器退出0，
录制Recording stopped、metadata落盘，无SIGTERM升级、无SIGKILL，锁释放。
因此，之前待确认的日志保护与两个辅助进程修正后整栈正常关闭，在这次现场会话收尾通过。
这只是退出通过，不把本轮未起步的探索写成建图通过。

证据：logs/acceptance/new_room_rectangle_20261026/，含原始几何、scan/map快照、
cardboard_control对照、start_review.json及shutdown_result.json。
原正式会话日志和已结束的rosbag保留。本轮未修改、烧录固件，未校准或清故障。

## 后续用户操作

纸板暂时保留，现场看护、线缆及供电条件维持。若继续本次矩形新建地图，
用户在Jetson终端执行（本轮未代为执行）：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

从当前位置/朝向重新建立原点与空白地图，旧数据保留。
PC仍使用room_mapping.rviz；新地图发布后替换旧显示，RViz不负责启动底盘。
