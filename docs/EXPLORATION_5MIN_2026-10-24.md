# 2026-10-24 重定位后自动探索：5分钟测试记录

当前状态：负载配置经隔离回放与126秒实车验证；当前探索因候选前沿全部尝试/黑名单自动结束，地图已保存，节点运行但探索暂停。5分钟持续探索与全场覆盖仍未通过。

## 前置与配置

搬动车辆后先在昨日保存图做静止重定位，用户确认地图/激光重合、模型位置与朝向正确。见 [重定位记录](RELOCALIZATION_AFTER_MOVE_2026-10-24.md)。之后保存新估计位姿并重载同一图续建，未沿用昨日终点、未从空图开始。

Jetson Orin Nano Super / Ubuntu 22.04 / ROS Humble；工作空间 SLAM Toolbox 2.6.10 + runtime patch v1。固件按工程师交付为0.19.1，本轮未修改、烧录或自动校准。配置、关键软件SHA256见 version_manifest.json。速度命令上限0.15m/s和0.40rad/s；底盘、碰撞、雷达断流与校准门控保持。

自动探索选边界，不使用固定人工路线；估计轨迹在 rosbag 及 odom_estimated_path.csv、matched_map_estimated_path.csv 中，无外部测量，不用于绝对距离/角度精度验收。

## 首段：真实障碍导致约148秒提前暂停

- 用户授权最多300秒；机器人监督器上限300秒。观察器310秒仅为等待监督器结束的上限，不是延长运动授权。
- 实际约148秒后由ROS工程师调用现有暂停服务结束；其中约58秒时已触发 PolygonStop，之后持续受阻约90秒，并非一直行驶148秒。
- 里程计估计累计3.785m，已知地图格50252→50909，新增657格。
- 最终 /cmd_vel 为0，四轮反馈均为0，底盘IDLE，运行与控制故障NONE。用户确认停车、无碰撞、RViz对齐。
- 无TF外推、扫描滤波丢弃、STATUS超时或底盘ERROR；9次导航目标失败（无成功日志），包括进展失败及1次规划器错误。不能据此宣称探索完整覆盖或5分钟通过。
- 匹配位姿最大源延迟约2.330秒；广播TF的当前时间不等于匹配实时。
- 最终速度出口实测峰值为命令0.15m/s、0.40rad/s；EKF估计速度峰值约0.203m/s、0.640rad/s，不能将命令上限称为实际车速硬上限。

碰撞证据：首段停车后53帧静止扫描，每帧5–8个点落在保护区内，base坐标x=-0.248至-0.226m、y=+0.212至+0.230m，为左后方。用户确认确是椅子挡路。保护区x=[-0.28,0.30]m、y=±0.23m，max_points=2。

rosbag 对照：受阻窗口内导航原始/平滑命令仍有非零值；碰撞输出在超出stop_pub_timeout后停止发包，最终scan_cmd_vel_guard持续输出零。本轮无底盘安全锁，不能通过解锁或放宽保护解决真实障碍。见 collision_pipeline_evidence.json。

地图四文件已另存 `/home/jetson/rosdemo_maps/auto_explore_partial_20261024_trial1`；检查点 `/home/jetson/rosdemo_checkpoints/20261024_exploration_partial_trial1`。不覆盖昨日地图或旧active定位指针。

## 第二段：移开椅子后重新计时

用户确认只移椅子、小车未动、通道清空。连续55帧扫描保护区点数均为0，重新只读就绪检查通过。沿用同一ROS栈与地图，探索启用时独立300秒计时重新开始，无自动复位/解锁，无安全配置变更。

第二段在启动后54.356秒由监督器以 Missing/stale map 自动暂停，首个1Hz状态消息于55.254秒报告暂停。最终观察器的 Paused by operator 是退出清理的服务调用，不是最初触发原因；见launch.log与trial.jsonl。

本段估计行驶5.853m，新增184个已知格；四轮停止、底盘IDLE无故障，用户确认无碰撞、RViz对齐。无TF外推、扫描缓存丢弃、STATUS超时或底盘ERROR，1次导航目标失败。

最近地图于1792817037.966秒收到，源stamp=1792817034.237；自动暂停1792817040.310秒时，源龄6.072秒，接收龄仅约2.344秒。地图并非完全断流，当前匹配/地图处理延迟触发保留的源龄门控。最大位姿源延迟4.282秒，地图最大接收间隔3.680秒。未重打传感器时间戳或放宽门控。

第二段四文件另存 `/home/jetson/rosdemo_maps/auto_explore_partial_20261024_trial2`，随后正常停止实车栈，避免测试回放时接入硬件。证据在首段目录下 after_chair_removed/。

隔离回放候选配置：官方异步README建议 scan_queue_size=1（此前10）；minimum_time_interval由0.5改为1.0秒以减小匹配负载；map_update_interval由2改为1秒。原始/scan仍10Hz，.05m/.1rad运动门控、碰撞/雷达/底盘/地图安全检查保持。仅对录制的scan与TF回放，去除原map→odom，ROS域77、仅本机；无速度话题和硬件节点。候选尚需以回放及实车结果验收，不能提前宣称修复通过。

## 证据入口

`logs/exploration/real_300s_20261024/`：start.sh、mapper_resume.yaml、nav2.yaml、version_manifest.json、preflight.json、trial.json/jsonl、launch.log、rosbag/、analysis.json、collision_static_check.json、early_pause.json、save/saved_state.json。

首段结束时仅安全暂停，节点仍运行，第二段由明确现场确认后再启用；未设置开机自启，不重复启动底盘。

## 离线回放对照

两组均回放同一约67秒录制路线，仅scan/tf，无硬件和速度输出。首组队列1、匹配间隔1秒、地图重绘1秒：最大地图源龄7.161秒，6秒门控违反25个采样点，拒绝用于实车。重绘频率增加没有减轻积压。

第二组队列1、匹配间隔1秒、地图重绘3秒：实测22张地图、51个匹配位姿，最大地图源龄4.573秒、最大接收间隔3.149秒、最大匹配位姿源龄2.195秒，6秒门控违反0；验证了这段有限回放，没有宣称所有场景实时。启动时1帧因初始TF到达顺序被丢弃，记录保留。

安全/底盘/扫描/地图超时值、速度上限及TF补丁均未更改；工作空间SLAM二进制未改。实车候选恢复最新trial2地图，按确认停车估计位姿启动，探索仍暂停，下一段结果单独保存于 `logs/exploration/real_300s_low_load_20261024/`。

## 负载配置实车结果与最新保存

2026-10-24候选实车独立运行：实际启用1792817591.8154254秒，结束1792817717.9080043秒，连续126.093秒。最后探索器源码分支为frontiers非空，但所有候选均匹配黑名单，日志“All frontiers traversed/tried out”。监督器随后暂停；不是地图超时，也不是300秒到时或完整覆盖证明。

- 估计里程11.4369m；地图已知格51093→51718，新增625格。地图220×311格、0.05m分辨率。
- 用户确认正常行驶转向、无碰撞、已停车、RViz地图/激光对齐。最终命令与四轮速度0、IDLE、故障NONE；未自动清锁或校准。
- 无TF外推、扫描缓存丢弃、STATUS超时、底盘ERROR或控制频率警告。4个导航目标失败（规划器WARN未能生成路径），无成功日志，因此本段不能认定所有前沿均可达或导航精度通过。
- 实测/map收到时最大源龄2.197秒，两张图之间源龄上界5.296秒，最大接收间隔3.602秒；原6秒门控保持，本段未再触发。最大匹配位姿源龄3.678秒、匹配接收间隔3.877秒，尚非严格实时性能证明。
- 最终命令出口峰值0.15m/s、0.40rad/s；EKF估计峰值0.192m/s、0.626rad/s，命令限幅不能写成实际车速硬上限。

队列1、匹配间隔1秒、地图重绘3秒已保存到工作空间默认mapper_exploration.yaml，并本机编译rosdemo_exploration；与实车使用值相同。仅修改建图负载参数，固件、轮距/轮径、IMU换算、各安全超时、碰撞区和速度上限均未修改。历史冻结检查点保留原配置。

最新四文件 `/home/jetson/rosdemo_maps/auto_explore_20261024_low_load` 保存成功。最新检查点 `/home/jetson/rosdemo_checkpoints/20261024_exploration_saved` 含地图、估计停车位姿、mapper/nav2/localization配置与SHA256。旧active定位指针未替换。当前ROS栈仍运行，探索暂停、命令0；不重复启动底盘。

验收区分：昨日保存图在搬动后的静止重定位通过；本段建图运行与保存通过有限场景观察；最新图重载定位尚未测试；5分钟持续探索未跑满，全场覆盖和精确导航尚未验收。下一步优先核对4个失败目标与前沿黑名单，再在有可达新区域的场地做长段，而不是简单重复启动消耗时间。

最新证据 `logs/exploration/real_300s_low_load_20261024/`：system_versions.json、version_manifest.json、start.sh、preflight.json、trial.json/jsonl、analysis.json、map_timing.json、rosbag、轨迹CSV、save/saved_state.json、build_defaults.log。
