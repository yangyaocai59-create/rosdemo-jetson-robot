# Nav2车体轮廓与代价地图准备

日期：2026-10-18，Asia/Shanghai。用户已同意在手动建图、原位重载定位及10分钟静止持续运行验收后进入此准备阶段。

当前状态：实测footprint配置、PC静止代价地图预览、临时障碍标记/清除、一次短路径计算及PC视觉确认通过；已修复全局scan源高度上限遗漏。隔离速度输出的控制链/取消检查通过，雷达断流诊断正在准备拔插。仍为enable_motion=false，自主行驶、实车停止性能与断流停车未验收。

后续更新：已增加`scan_cmd_vel_guard`故障闭锁节点。它只在扫描新鲜且收到上游命令时转发速度；扫描超过0.35s未更新时强制发布零速。当前只接在隔离预览输出，未接通实际`/cmd_vel`。

## 当前实际检查

- Jetson上navigation2、nav2_bringup、costmap_2d、controller、planner、BT、生命周期管理、Navfn、RPP、速度平滑及碰撞监控依赖均已安装，版本明细见本轮dependencies.txt；不需再次下载Nav2。
- 已有rosdemo_navigation源码包及配置、launch、行为树和PC RViz文件；参数/launch/行为树可解析，实测尺寸修改后Jetson本机colcon编译通过，预览插件加载及生命周期结果见下文。
- 底盘3592、EKF3594、雷达3648和SLAM定位4252保持现有会话；新Nav2只运行隔离输出的预览，未发送导航目标或非零指令，不连接底盘速度输入。
- 准备开始时全局/局部costmap暂定轮廓为36×30cm；已根据后续用户实测更新为32.5×26cm，独立padding仍为0.01m，实际参数见下文。
- 当前碰撞监控停车区x=[-0.28,0.30]m、y=[-0.23,0.23]m亦需随实物轮廓核对，不能仅修改costmap而忽略停车区包络。
- 默认navigation.launch.py输出/navigation/cmd_vel_preview，只有显式enable_motion=true才输出/cmd_vel。本阶段不启用运动，不重启底盘/传感器，不改固件或既有安全门控。

## 待补充的实测数据

参考点为四个车轮中心组成矩形的中心，亦为当前模型base_footprint/base_link水平原点；+X车头、+Y车体左侧。量整车在水平面上的投影外侧边界，包含轮胎、支架、设备和固定线缆外伸；不提前把安全余量加进实物读数。

| 距中心的实物外伸 | 单位cm | 状态 |
| --- | --- | --- |
| 前方F | 16 | 已写入全局/局部costmap |
| 后方B | 16.5 | 已写入全局/局部costmap |
| 左侧L | 13 | 已写入全局/局部costmap |
| 右侧R | 13 | 已写入全局/局部costmap |

得到数据后，矩形候选点按米换算为[F,L]、[F,-R]、[-B,-R]、[-B,L]，同时用于全局/局部costmap；余量另设。该参考允许前后或左右不对称。

物理轮中心距18.5×21.5cm用于定位上述参考点，不能代替整车外轮廓。URDF底板32×23cm及轮胎尺寸是模型参数，本步骤以实际整机包络为依据；有效里程计轮距0.395m不因配置footprint而修改。

## 下一步顺序

1. 取得上述四个实物尺寸，更新一致的全局/局部footprint，核对停车区及余量，并记录原始读数和参数差异。
2. Jetson本机编译相关包，先只做隔离速度输出的代价地图/规划预览；确认footprint、障碍标记/清除、膨胀和TF，再安排规划检查。
3. 自主低速控制和断流/取消停车单独验收，预览未通过前不启用运动，不配开机自启。

证据：`/home/jetson/rosdemo_jetson_ws/logs/navigation/footprint_preparation_20261018_132145/`内dependencies.txt、preparation.json、config_before_measurement/。

前一阶段正式结论见[建图与重载定位验收](../rosdemo_mapping/JETSON_MAPPING_LOCALIZATION_ACCEPTANCE_2026-10-18.md)。历史STATUS超时根因仍开放，不因本轮未复现而标为修复。

## 实测尺寸更新

用户补充前16cm、后16.5cm、左右各13cm。按该读数写入全局/局部物理轮廓：`[[0.16,0.13],[0.16,-0.13],[-0.165,-0.13],[-0.165,0.13]]`，保留独立1cm padding。物理包络32.5×26cm，加padding后34.5×28cm，中心未因前后不对称而移动。

原停车区保持x=[-0.28,0.30]m、y=[-0.23,0.23]m；几何上覆盖加padding的包络，边界外余量前13cm、后10.5cm、左右9cm。仅核对包含关系，不据此宣布停车性能或断雷达停车验收通过。膨胀半径0.40m和代价缩放3.0暂不改变，先看实际代价地图。

## 本机编译与隔离输出预览

实际执行`colcon build --packages-select rosdemo_navigation --symlink-install`，1包通过；安装路径参数已核对为上述实测footprint。原底盘等节点保持不动，只执行：

```bash
# Jetson端，本次已由助手启动；不要重复运行。
ros2 launch --noninteractive rosdemo_navigation navigation.launch.py enable_motion:=false
```

launch4939。五个Nav2业务节点和全局/局部costmap生命周期节点实测均为active。读取22秒实况：局部costmap为odom坐标、60×60格/3×3m，全局为map坐标、189×304格，均0.05m/格；两个costmap运行时参数footprint、padding一致且符合用户尺寸。

全局/局部published_footprint均有数据；各自栅格中心落在轮廓内的样本分别35/41个，没有unknown或99/100碰撞代价值，最大代价值分别81/80（受附近障碍膨胀影响）。此离散检查不能代替连续几何碰撞验证。用户随后明确确认“轮廓、代价地图、地图激光和TF都正常”，本次静止footprint/代价地图预览通过。

实测/cmd_vel发布者0，底盘只订阅实际/cmd_vel；碰撞监控最终发布/navigation/cmd_vel_preview。另向隔离的/navigation/cmd_vel_raw发送25个全零Twist，接收14个全零preview输出及停车区多边形；实际/cmd_vel仍无发布者。未发送非零速度或导航目标，四轮最大速度0。该项验证零速链路和话题隔离，不代表非零控制、急停或雷达断流停车通过。

PC导航RViz默认显示局部代价地图与黄色轮廓。停车区图层暂关闭（无持续命令输入时不持续发布），后续停车区专项检查再打开；避免此阶段把无新多边形消息误作TF错误。下一步只核对PC画面，不点击目标、不启用实车模式。

本轮证据目录补充：measurements.json、nav2_measured.yaml、build.log；preview/command.json、navigation.log、readonly_check.json、costmaps.npz、footprint_cost_check.json、zero_chain_check.json。

## 障碍标记/清除检查准备

静止预览获得PC确认后，下一小步仅以纸板/纸箱在静止车头前形成临时新障碍，对照摆放前、摆放后和移走后的扫描及全局/局部代价地图。先采无新增物体的基线，再请用户摆放；两阶段结果确认前不进行路径规划，不启用实车速度输出。

只读工具tools/nav_costmap_snapshot.py保存两个costmap栅格、扫描范围数组、坐标变换和轮速/命令状态。此工具不创建任何速度发布者。证据目录obstacle_mark_clear/，当前标记和清除仍待实测，不预先判通过。

首次摆放后采集12s：前向±20°扫描范围中位数仍约103.9cm（雷达中心参考），与基线相同；预期前方区域未看到新增近障碍。右前约-53°至-54°出现3束约69–70.5cm新近点，另外其他方向也有变化，目标身份未确定。未把这些点冒认为纸板，尚不评价Nav2是否漏标记；已请用户核对实际摆放位置、正面朝向与扫描窗口高度。四轮零速、无实际cmd_vel发布者。本次标记与清除不判通过，不进行移除或规划，先处理此观察不符。原始记录保留在obstacle_present/，说明placement_issue.json。

## 重新摆放后发现全局高度过滤配置遗漏，已修正复测

用户确认重新将纸板放在车头正前方、正面对准并覆盖扫描窗口。obstacle_present_retry1采到52个新前向角度点，估计前表面距雷达中心沿车头方向约51.90cm（距车体中心约60.90cm），横向可见投影约-5.0至+18.1cm；不作为独立精密尺寸真值。

此时局部ROI新增6个100占用格，全局ROI仍无新增100格，与基线一致，不能整体判通过。直接参数服务确认全局obstacle_layer.scan.max_obstacle_height实际为0.0m，局部为1.0m；原助手准备的全局配置漏写该观测源参数。Humble[ObstacleLayer实现](https://raw.githubusercontent.com/ros-navigation/navigation2/humble/nav2_costmap_2d/plugins/obstacle_layer.cpp)中每个观测源高度上限默认0m，独立于层级的2m上限；[ObservationBuffer实现](https://raw.githubusercontent.com/ros-navigation/navigation2/humble/nav2_costmap_2d/src/observation_buffer.cpp)按变换后点的Z过滤。当前扫描平面z=0.2275m，能够解释局部正常但全局没有新标记。

仅在全局scan源补min_obstacle_height=0.0、max_obstacle_height=1.0，与局部一致，Jetson本机重新编译通过。只退出旧Nav2预览4939并启动新隔离预览5619；底盘3592、EKF3594、雷达3648、SLAM定位4252保持不变，不修改固件或安全门控。再次从运行服务确认全局max=1.0、五个业务节点active、实际/cmd_vel发布者0。

同一纸板保持不动，修正后采集18.01s：169帧扫描，新近点仍52个，位置仍约51.90cm；以车体XY目标ROI统计，全局和局部各新增5个100占用格，周围分别有23/22个99高代价格。基线ROI两者100格均0。地图位姿估计相对基线变化约0.88cm/0.10°，不当作真实车体运动。四轮零速、无实际cmd_vel，未发导航目标。

**障碍标记检查通过（本次目标、静止预览）**。高度过滤遗漏已通过运行参数和同物体修正前/后对照验证，不能将首次全局漏标略过。清除尚未验收，已请用户移走物体后采集；暂不开始规划。

补充证据：obstacle_mark_clear/内obstacle_present_retry1/、comparison_obstacle_present_retry1.json、global_parameters_service_before_fix.json、local_parameters_before_fix.yaml、height_filter_fix.json、obstacle_present_height_fixed/、comparison_obstacle_present_height_fixed.json；preview_height_fix/内restart.json、build.log、command.json、navigation.log、nav2.yaml、runtime_verification.json。原全局CLI参数dump曾返回Node not found，随后直接参数服务成功；未将空CLI文件当作有效配置证据。

## 移走障碍后的清除检查：通过

用户确认物体已移走并离开扫描区域，车辆保持原位。随后12.00s只读采样取得120帧扫描，目标ROI内新近点由52降至0；局部/全局的临时100占用格均由5降至0，四轮速度0、实际cmd_vel发布者0。局部ROI剩5个普通膨胀格（最高51），全局保留原背景8个99格及20个普通膨胀格，与基线一致；不把原有墙面膨胀区误认为纸板残影，也不宣称所有代价均归零。

本次新障碍标记及移走后清除均通过。没有实时标注物体离开扫描平面的准确时刻，因此未测得清除延迟，不能用12s采样长度冒称最大清除时间。证据obstacle_removed/snapshot.json、snapshot.npz，以及追加三阶段结果的comparison_obstacle_present_height_fixed.json。

## 单次路径规划预览：计算成功，PC确认待反馈

清除通过后，使用只读工具tools/nav_plan_preview.py，获取当前map→base_footprint姿态、已知全局代价地图及静止轮速。候选目标取当前车头前方0.4m、保持同向；41个候选中心线采样均在已知区域，代价值54–78，无未知或99/100格。

仅调用/compute_path_to_pose，类型nav2_msgs/action/ComputePathToPose，planner_id=GridBased、use_start=false。未调用NavigateToPose、FollowPath，工具不创建速度发布者。实际命令：

```bash
# Jetson端，本次已执行；不是让车行驶的命令。
python3 ~/rosdemo_jetson_ws/tools/nav_plan_preview.py \
  ~/rosdemo_jetson_ws/logs/navigation/footprint_preparation_20261018_132145/planning_preview \
  --distance 0.4
```

返回SUCCEEDED（status=4），map坐标路径20个姿态点、长度0.49717m，计算时间约1.38ms。返回首点与请求前观察姿态相差约1.87cm，末点与目标坐标一致；这些是规划结果对照，不是实际导航精度。路径最大横向偏移约14.08cm，属于本次算法返回曲线，待PC核对实物空间；路径点中心格代价值0–78、无未知/99/100格。这不是完整扫掠车体的几何碰撞验证。

规划前后实际cmd_vel发布者0、速度消息0、轮速0，未驱动车轮。已请用户在PC查看橙色Planned path是否位于可通行区域，反馈前只记规划计算成功，不宣布实车导航通过。

预览高度修正后的日志仍有少量全局TF消息过滤“早于缓存”信息，已保留，标记/清除实测正常；不将其写成零丢帧。原STATUS超时未再次出现但根因仍开放。实车控制前仍需单独核对链路、取消/停车和扫描断流，不自动扩大超时。

规划证据：planning_preview/request.json、result.json、path_quality_notes.json；预览运行日志保留preview_height_fix/navigation.log。

## 路径视觉确认及隔离预览中的取消检查

用户确认“路径显示正常、不穿障碍，小车静止”，本次短路径规划计算/视觉预览通过，不等于实际跟踪通过。

随后使用tools/nav_preview_cancel_check.py。先从运行参数服务验证collision_monitor输出仍为/navigation/cmd_vel_preview、输入为/navigation/cmd_vel_smoothed，实际/cmd_vel无发布者、车轮静止、扫描新鲜、底盘不订阅预览输出。仅在该隔离条件下发送一次NavigateToPose预览目标（车头前约0.4m），运行2秒后取消，未接通底盘速度。

取消请求返回code=0，动作结果CANCELED（status=5）。控制器raw有40个非零样本，平滑器/预览各41个非零样本；本轮输出仅角速度，raw峰值约0.02148rad/s、preview约0.02121rad/s，vx均0。车辆不动时反馈未随命令改变，不能据此宣称已验证实车旋转或直线加速。

取消后观察到raw零速约43ms、smoothed约93ms、最终preview约124ms；这些是本机订阅观察延迟，不是物理制动距离或网络端到端保证。实际/cmd_vel消息及发布者均0，四轮始终零速。

控制器本轮打印3次20Hz循环超时警告。观察器所见raw最大接收间隔约102ms，smoothed约55ms、preview约62ms；因此保留调度/数据时序问题，不写为控制循环严格稳定20Hz或已修复此前STATUS超时。两秒预览取消功能通过，尚不足以放行实车自主控制。

证据control_cancel_preview/precheck.json、samples.json、result.json、timing_notes.json及预览运行日志。

## 雷达断流隔离诊断：进行中

Humble本机头文件Source/Scan接口及官方[Source实现](https://raw.githubusercontent.com/ros-navigation/navigation2/humble/nav2_collision_monitor/src/source.cpp)、[Scan实现](https://raw.githubusercontent.com/ros-navigation/navigation2/humble/nav2_collision_monitor/src/scan.cpp)显示，过期源会被忽略，单凭source_timeout=0.5不能认定下游持续输入时一定输出零；这需要实际测试，不能提前宣称通过。

已启动有界诊断tools/nav_lidar_loss_preview_probe.py：再次验证输出隔离和车轮静止后，仅向/navigation/cmd_vel_raw送0.04m/s预览输入，观察雷达断流时的最终preview；不会创建实际/cmd_vel发布者。最长等待180s，确认扫描停止1.5s后停止探针非零输入并发零速收尾；若实际速度发布者出现或观察到车轮转动会退出并收尾。诊断已观测到正常扫描下非零preview输出并写ready.json，随后请求用户仅拔雷达USB，STM32和供电保持不动。

当前尚待用户拔插，未把源失效行为、完整上游控制器断流反应或实车停车写为通过。证据lidar_loss_preview_before_fix/内precheck.json、ready.json、checkpoint.json，结束后将补samples.json、result.json。

## 扫描看门复测：隔离输出归零通过

原始断流探针发现：仅依赖collision_monitor的`source_timeout`时，扫描过期后仍有非零预览输出；该次不通过且不用于验收。随后增加`scan_cmd_vel_guard`，将collision_monitor输出改为内部`/navigation/cmd_vel_collision`，由看门转发到预览或实际输出。看门使用接收时间超时0.35s，缺少新扫描或上游命令时发布零Twist。

重新启动底盘/EKF、雷达、保存地图定位及隔离Nav2预览后，静止状态确认雷达约10Hz、轮速0、实际`/cmd_vel`无发布者。第二次隔离探针正常扫描时确认非零预览输出；用户拔掉RPLIDAR后，扫描过期被检测，非零预览输出0次，观察到11个零速输出，实际`/cmd_vel`发布者0。探针仍记录极小轮速反馈峰值约0.056rad/s，因此不将其写为实车停车性能通过；本小步只验证看门在隔离预览中的逻辑闭锁。

雷达插回后20s静止恢复检查：扫描190帧/10.010Hz、健康RUNNING、generation=2、rejected_scans=0，底盘IDLE/NONE、实际`/cmd_vel`发布者0、最大轮速0。最后一个轮关节位置约-0.004rad，记录保留为反馈微小变化，未据此断言车体移动。

证据：`logs/navigation/restart_after_lidar_loss_20261018_1635/guarded_probe_1650/`内ready.json、result.json、acceptance.json；post_guard_restore_static.json；对应nav_preview_guarded_v2日志。此前`lidar_loss_preview_before_fix/result.json`保留原始失败：扫描过期后仍有8个非零预览样本及一次小轮速反馈，不能覆盖本次修正结论。

本次看门只读/隔离验证通过；实际自主控制、断流时实车停车距离、底盘安全门控交互仍未验收。继续保持`enable_motion=false`，不直接开始实车导航。

## 第一次真实低速导航：短目标通过

在隔离看门复测后，用户确认现场具备地面空间、线缆余量、PC RViz和立即停车条件。第一次真实模式尝试先因底盘上一会话的motion gate锁存被拒绝：Nav2输出存在，但底盘日志明确`ignoring /cmd_vel: motion gate is not ready`，轮速为0，动作最终因无进度失败；未调用自动清故障服务。

随后完整重建底盘/EKF、雷达和保存地图定位会话，日志重新出现`motion gate ready; only a new cmd_vel received after this point can move`，无STATUS超时。真实模式`enable_motion=true`启动后，用户确认发送车头前方约40cm短目标。

目标执行结果（证据目录`nav_real_prepare/retry_after_session_restart/goal_40cm/`）：

- Nav2动作结果`SUCCEEDED`（status=4），未触发安全取消；
- `/cmd_vel`峰值线速度0.08m/s，角速度峰值约0.0379rad/s；
- 四轮JointState从全0到约[9.429,9.393,9.534,9.634]rad，按轮半径0.0325m平均估算约30.9cm；
- 用户现场确认实测距离确为30.9cm，说明编码器估计与实车距离一致。目标名义40cm而实际30.9cm来自Nav2的目标容差/成功判定，不能把两者写成同一距离；
- 目标结束后底盘IDLE/NONE、轮速0；未出现STATUS timeout；
- 本次验证了真实低速输出、看门、底盘执行、自动停止和短距离尺度。仍未覆盖转向、障碍绕行、取消中的实车制动距离、雷达断流时实车停止和更长路线。

用户尚需补充现场方向、运动平稳性及RViz地图/激光对齐观察，随后才记录视觉与操控体验结论。自主导航仍不应直接进入长路线或未知环境。
