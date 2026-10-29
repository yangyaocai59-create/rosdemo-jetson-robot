# 回退0.19.1后的区域续建记录（2026-10-25）

用户报告已恢复0.19.1-effective-track-candidate（delivery-v0.19.1-20261023、交接a68b395），要求继续此前任务，不再重复IMU/轮距回归。本次完成静止重定位、绕墙入区和原6×6m内300秒自动行驶续建。地图及停车检查点已保存，当前建图栈保持暂停，没有活动的途经点客户端。相机暂缓。没有修改/烧录固件或重新校准IMU，固件版本来自用户确认，未另开UART读取版本横幅。

## 静止恢复

用户说明车辆已放回最初起点，以(0,0,0)作为初始搜索猜测加载最近保存图；原停车位姿因后续直行已失效，没有沿用same-pose。匹配估计约(0.67,0.19,0.003rad)，用户在PC确认地图/激光/实车朝向对齐。底盘IDLE无故障，IMU bias有效，四轮为零。首先运行速度输入隔离的静止定位，确认后正常退出旧栈，再用已确认位置启动暂停mapping，避免重复底盘。

## 绕墙入区

起点附近有固定墙面，用户确认不能移走。首次直接路线因0.60m额外中心净距筛选失败，记录保留；这项额外筛选不等同车体碰撞边界。进一步按实测footprint(前0.16、后0.165、左右0.13m)、padding0.01m、全朝向外接圆半径0.22006m，再扣除半格对角0.03536m核对车体净距。直接路线的最小额外车体净距仅0.1086m，低于本次采用的0.15m审查余量，仍拒绝。没有修改运行期Nav2、碰撞监控、扫描时效或底盘门控。

离线安全栅格搜索找到绕墙角通道，再由现有ComputePathToPose逐段核对：先到(1.82,0.32,π/2)，再到原入口(1.7,3.0,0)，计划总长3.8399m，最小额外车体净距0.1569m。只对这段入区采用实际footprint审查替代原0.60m额外中心余量，原界限x=[0,2.4]、y=[-0.4,3.6]m和速度/运行门控不变。取得用户现场明确授权后才发送真实目标。

实际启用36.701秒，两个目标均成功，轮式估计3.868m，越界0、底盘故障0、最终指令/四轮零速；用户确认正常、无碰撞、停车、显示对齐。保存入区图central_v0191_entry_20261025及检查点robot_20261025_202334_625362，然后正常切换到300秒暂停栈。

## 300秒区域续建：通过

原map范围x=[0,6]、y=[2,8]m；连接段1.831m，循环13.612m。路线E(3.5,3.0)→A(3.5,7.4)→B(0.7,7.4)→C(1.7,4.8)→D(1.7,3.0)→E，各段规划保留0.60m中心净距审查，实际最小0.65m。首个只读规划请求出现action应答超时，服务器日志Failed to send goal response保留于planning_attempt1.log及frontend.log；未发送行驶目标。只读规划器等待应答端点发现后重试成功，没有修改运行期控制器/驱动或放宽安全超时。

| 项目 | 实际记录 |
|---|---|
| 监督器启用时长 | 300.049秒 |
| 结束原因 | Configured exploration time limit reached |
| 完成途经点 | 12 |
| 轮式估计路程 | 33.842m |
| 匹配位姿越界 | 0 |
| 指令上限/峰值 | 0.15m/s、0.40rad/s |
| 地图接收 | 236张 |
| 地图接收时源龄最大值 | 1.781秒 |
| 相邻接收前持有源龄最大值 | 3.806秒，未触发6秒门控 |
| 地图最大接收间隔 | 2.601秒 |
| 底盘故障/客户端错误 | 0 / 无 |
| 最终指令及四轮反馈 | 全部为0 |
| 现场结果 | 运动正常、无碰撞、已停车、显示对齐 |

运行采用SLAM Toolbox2.6.10补丁v4、1秒请求周期、2线程快照、闭环开启、publish_graph=false，原UDP-only、ROS域0；PC只开RViz，Jetson不做可视化。EKF唯一发布/odom与odom→base_footprint，底盘保留/wheel/odometry；正式速度出口只有scan_cmd_vel_guard。ROS驱动、几何尺寸、RAW v2一次偏置换算、EKF和TF均未改。

这是已知区域有限路线内的自动续建通过，不是整图前沿覆盖、外部角度/尺寸精度或长期温漂验收。所有路径、位姿和误差是机载估计。本轮未再触发0.20.5出现的HEALTH_MANAGER，但两次地图/起点/指令时序不同，不能仅凭此确认新固件故障根因。旧失败记录与工程师核对说明均保留。

## 保存、运行状态与后续

地图：`/home/jetson/rosdemo_maps/central_v0191_resume_20261025`，yaml/pgm/posegraph/data齐全。SerializePoseGraph成功，map_saver_cli使用transient-local及8秒地图订阅等待成功；只设置保存进程的订阅等待，不修改运动安全时效。

检查点：`/home/jetson/rosdemo_checkpoints/robot_20261025_203251_761847`，latest已更新。停车估计(3.535104,7.398721,3.105410rad)，仅限车体未移动时作为下次恢复初值。关键配置/地图/源码/二进制哈希记录在manifest.json。保存元数据中mapping_300s_completed和acceptance_passed均为true，acceptance_scope明确限定为原区域300秒续建；independent_reload_accepted=false，未将保存成功宣称为独立新图重载定位通过。

当前mapping保持暂停、目标已取消、客户端已退出；不重复启动底盘。未配置开机自启。新图本次未追加独立重载验收，也未追加运动。手动搬动车辆后需要重新静止定位。

## 实际执行入口与证据

静止恢复：`bash tools/robot.sh launch localize --checkpoint latest --initial-pose 0 0 0`；用户确认后以刚确认的pose恢复mapping，具体实参及进程在entry/process.json。入区和区域任务均先`launch mapping --real --checkpoint ... --route ...`启动暂停栈，再经路径核对和明确现场授权，由证据目录内run_trial.py调用现有bounded_waypoint_trial.py；客户端仅发送Nav2目标和心跳，不直接生成速度。正式巡航命令及参数在patrol/process.json、motion_authorization.json、route.json中。

证据根目录：`logs/navigation/v0191_rollback_resume_20261025_200706/`。关键文件：checkpoint_check.json、readiness.json[l]、pc_alignment_confirmation.json；entry/planning.log、geometry_review.json、safe_corridor_connectivity.json、detour_geometry_review.json、trial.json[l]、metrics.json、rosbag及onsite_confirmation.json；patrol/planning_attempt1.log、planning.log、preflight.json、route.json、trial.json[l]、metrics.json、map_timing.json、rosbag、onsite_confirmation.json；entry_save及final_save保存事务。所有旧地图与旧版本记录保留。
