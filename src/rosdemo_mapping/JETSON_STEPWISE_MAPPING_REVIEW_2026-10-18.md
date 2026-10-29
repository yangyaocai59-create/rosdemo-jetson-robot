# 手动建图分步复核（2026-10-18）

## 当前判定

本轮局部手动建图已由用户现场确认通过，地图栅格及位姿图已保存；原位重载、静止和短距离前进/后退定位检查通过；10分钟静止持续运行通过（保留偶发接收间隔及历史STATUS超时根因未关闭的限制）。独立完整尺寸精度、标准矩形回正及任意未知起点全局重定位未验收。没有启动Nav2；固件及底盘安全参数未修改。以下历史分步结论保留，当前状态以本节及末尾更新为准。汇总报告见[JETSON_MAPPING_LOCALIZATION_ACCEPTANCE_2026-10-18.md](JETSON_MAPPING_LOCALIZATION_ACCEPTANCE_2026-10-18.md)。

此前仅凭地图放射状自由区/未知区条带判断重复扫描、建图失败，依据不足。新会话在车辆静止且位姿稳定时同样存在条带，不能据此确定墙面重影或闭环失败。scan_queue_size=10仍是待对照的实验设置，不能认定已修复地图问题。

## 短直行

使用同一份底盘/EKF/模型、C1、SLAM运行会话，用户PC以0.04m/s前进一次，用户报告运动、松键停车及RViz墙面激光对齐正常，遥控退出。

- 有效非零速度指令跨度：3.270s；只有正线速度，无角速度。
- EKF位移：0.1404m；SLAM位移：0.1304m。两者约1cm差异不是卷尺真值误差。
- 四轮最终速度均为0，底盘IDLE/NONE，无cmd_vel发布者。
- EKF最终仍有约-0.00097rad/s的IMU残余角速度估计，不将其写为严格零角速度。
- 462帧扫描，最大接收年龄约0.112s；观察器发现阶段后无TF查询错误。
- 基于移动前地图、0.2–4m有效激光端点，停车后99.61%距最近占用栅格不超过10cm；地图分辨率5cm，且位姿来自同一SLAM，此统计只能支持局部一致性，不能证明绝对精度。
- 协议CRC/版本/长度/回退/MCU溢出/丢帧计数为0；累计timestamp_duplicates为293，重复帧不作为新IMU采样，不能声称所有时间戳计数均为0。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_restart_20261018_121347/forward_only_121616/capture.json、capture.npz、analysis.json。

下一步：同一会话下短左转，验证局部扫描对齐，再决定是否进行规则闭环。不要跳到保存重载定位。

## 短左转

用户报告方向、停车和RViz对齐正常。有效wz=+0.20rad/s命令跨度3.703s，未发送线速度。

- EKF偏航约+17.097°；SLAM偏航约+17.091°。
- IMU按观察器接收时间积分约+17.082°，不是基于硬件源时间戳的精密角度标定。
- EKF平移约3.9mm；SLAM平移约29.4mm，两者不能当作真实车体位移，暂无地面位姿真值；SLAM位移小于一个5cm栅格，后续闭环需继续核对。
- 473帧扫描，最大接收年龄约0.145s，发现阶段5秒之后无TF查询错误。
- 以转动前地图为参考，0.2–4m端点距占用栅格10cm内比例：转动中99.73%，停车后99.64%。这反映局部一致性，不能独立证明绝对精度。
- 四轮最终零速、无cmd_vel发布者、底盘IDLE/NONE，IMU偏置有效、雷达healthy=True、rejected_scans=0。
- CRC/协议字段/时间回退/MCU溢出和发送丢帧为0；累计重复时间戳计数410，未将其误记为0。

短左转输入/停车/局部扫描对齐：通过。闭环及尺寸、重载定位和持续运行尚未通过。

证据：logs/acceptance/mapping_restart_20261018_121347/left_only_121739/capture.json、capture.npz、analysis.json。

## 左墙单距离核对：暂挂起

用户明确报告当前雷达扫描中心到车体左墙的垂直距离1.25m。未发送运动指令，静止采集91帧。在按现有yaw=pi转换到车体朝向的55°–125°扇区中，以各角度有效距离中位数拟合直线：140个有效方向中133个点属于主直线，线段跨度约1.866m，垂直距离1.3370m，拟合残差RMS约6.7mm；主法线约[-0.0438,+0.9990]，符合位于车体左侧。

与用户卷尺值相差约+87mm。该差异尚未归因：需确认现场同一墙面、当前停车位、雷达中心参考点和卷尺垂直方向，不能直接认定雷达比例/安装TF有误，也不能宣布单距离尺寸核对通过。已暂停往返运动，未修改任何传感器或固件参数。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_restart_20261018_121347/left_wall_125cm_122309/capture.json、capture.npz、wall_fit.json。

## 右侧实体墙复核：待确认参考点与车体移动

用户说明左侧可能为玻璃，改报右侧实体墙约1.18m。左侧玻璃读数暂不用于尺寸验收，尚未证明玻璃就是偏差原因。

静止采集120帧，按现有安装yaw=pi转换为车体方向。在右侧-125°到-55°扇区内129个有效方向中，99点构成主直线；拟合垂距约1.4543m，直线跨度约1.340m，RMS约2.2mm；右90°单束中位距离约1.4605m。与118cm口述近似读数差约27.4cm，待确认是否同一面墙、同一测量高度与雷达中心参考点。未调整range比例或安装TF。

与前一左墙采集比较：EKF航向改变约-86.84°，四轮累计关节位置仅右后轮改变一个编码器计数。提示可能存在手动转动/搬动车体，尚需用户确认，不能直接认定里程计或固件故障。若有未通过编码器观测的手动平移，应在核清测距后开启新SLAM会话，不沿用旧地图作闭环/尺寸通过证据。

当前采集期间无cmd_vel、四轮零速。证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_restart_20261018_121347/right_wall_118cm_122738/capture.json、capture.npz、wall_fit.json。

## 右墙读数澄清与会话重置

用户确认曾用手转动或搬动车体，先前118cm为计算错误；当前同一实体墙卷尺读数为145.5cm。与雷达主墙线拟合145.43cm相差约0.07cm，按当前报告精度写为约0.1cm。该一致性支持单墙静止测距核对通过，但不能据此宣称毫米级绝对精度、完整地图尺寸或闭环验收通过。

左墙125cm及右墙118cm均不作为有效比例标定依据；不修改雷达距离比例或安装TF。手动搬移使旧会话不能作为连续轨迹/闭环证据，保留旧数据后重启底盘/EKF/SLAM建立新的局部起点，不重新校准或写Flash，不修改或烧录固件。

## 约80cm前进：运行与局部一致性通过，精确距离待验收

用户确认停车刻度只能估计，故实际距离ground truth留空，不将目标80cm写成实测80cm，不计算轮径校准系数或百分比误差。不得据此标为完整地图尺寸或闭环通过。

- 非零vx=0.04m/s指令跨度20.214s，无角速度命令；
- 轮速里程计位移约0.8228m，EKF约0.8226m，SLAM约0.8126m，不能以这些输出相互接近代替独立真值；
- 732帧扫描，最大年龄0.109s，观察器发现阶段后无TF查询错误；
- 四轮最终速度0、无cmd_vel发布者，底盘IDLE/NONE，CRC/协议字段/时间回退/MCU溢出和发送丢帧0，累计timestamp_duplicates=237；
- 以前进前地图为参考，0.2–4m端点在10cm邻域内占比由99.99%降至停车后91.00%；包含新可见区域/遮挡变化，不能将该全扇区统计直接当作同一墙面质量；
- 对当前右侧实体墙单独在map系拟合，前后墙线方向差0.050°，法线offset差0.0175m（方向非严格一致，因此offset差只作局部近似），线内残差RMS约5.4mm/2.9mm。5cm栅格下局部墙面位置基本一致，仍无绝对位姿真值；
- 下一步仅沿原路径返回起点附近，验证重访局部一致性。原路往返不等同于SLAM已成功识别一次回环约束。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_measured_start_20261018_123118/forward_80cm_123243/capture.json、capture.npz、localization.json、localization.jsonl、analysis.json、trial.json、参数与版本快照。

## 原路后退：卷尺约80.5cm，单段参考比较

用户报告用卷尺测得后退距离约80.5cm，量测不确定度未指定。有效vx=-0.04m/s指令跨度19.919s，无角速度命令。

- 轮速位移约81.23cm，比报告卷尺值多0.73cm（参考差约+0.90%）；
- EKF位移约81.23cm，比卷尺多0.73cm（约+0.91%）；
- SLAM位移约79.23cm，比卷尺少1.27cm（约-1.57%）；
- 1634帧扫描，最大接收年龄约0.113s，观察器发现阶段后无TF查询错误；
- 四轮最终0速、cmd_vel无发布者、底盘IDLE/NONE；CRC/协议字段/时间回退/MCU溢出和丢帧为0，重复时间戳累计550；
- SLAM估计原始出发点至返回点相差约2.36cm、朝向约-0.89°；EKF估计约6.29cm、-4.48°。这两个数不是独立地面真值误差，不等于SLAM确认过回环约束。

单段距离与粗测值接近，但前进未量实值、后退只有一轮近似卷尺读数，不修改轮径/轮距，不宣布完整尺寸或闭环通过。

停车后四轮零速的约69.73s观察中，IMU积分约+1.239°，EKF约+1.238°，均值约1.07°/min。后续10s窗口变化率由约1.69降至0.77°/min。量尺时本体是否被碰动尚待确认，不据此断言纯静止漂移，也不自动重新校准。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_measured_start_20261018_123118/return_to_start_123510/capture.json、capture.npz、localization.json、localization.jsonl、analysis.json。

用户随后确认后退停车后仅靠近读尺，未碰动车体或轮子。因此上述停车后航向变化按本次未触碰静止残余偏航记录；下一步无校准、无参数变化地补测60秒，对比EKF与SLAM位姿。

## 停车后稳定状态60s复测

用户确认车体/轮子未触碰后，未校准、未写Flash、未改参数、未发速度指令，保持既有底盘/EKF/雷达/SLAM连续运行，补采一段60秒静止数据。

- IMU源频率100.002Hz，Z积分+0.00355°；EKF50.001Hz，yaw变化+0.00873°、位置变化0；
- 同时段SLAM yaw变化约+0.00203°、平移数值近0（约6.6e-15m，仅说明估计值未变，不是实际绝对精度）；
- 四轮计数与速度不变，无cmd_vel；发现阶段后无TF查询错误，USB/传感器/底盘健康；
- 协议错误0，累计timestamp_duplicates=811，未将重复帧计数写为0。

本段稳定状态静止检查通过，不覆盖刚停车后约70秒出现的1.24°偏航，也不代表温度/运动长期漂移验收通过。

参考v0.18.4源码imu_config.h/imu_service.c：严格静止候选保持3秒后每100ms按1/512残差更新RAM偏置；理想恒定raw均值下单极点时间常数约51秒，实际受原始噪声、温度变化和互锁重置影响。该机制与残余逐步收敛现象相符，是解释线索而非已证明全部根因。ROS每帧使用上报bias一次换算，没有二次扣偏或硬编码修正。

当前可继续手动局部闭环检查，但保留“运动后需收敛”的限制；完整闭环/第二方向尺寸、地图保存重载定位及持续运行仍待验收。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_measured_start_20261018_123118/post_motion_static_60s_123936/capture.json、capture.npz、localization.json、localization.jsonl、analysis.json。完整运行日志保存在同会话根目录的base_ekf.log、lidar.log、mapping.log。

## 矩形路线未执行：上位机STATUS超时锁存

ROS时间1792298540.460927953（2026-10-18约12:42:20）底盘日志明确出现STATUS telemetry timeout，随后PC非零cmd_vel虽然被ROS观察到，但因motion gate not ready被驱动拒绝。四轮速度与计数全程未变，本轮不能算矩形或闭环测试。

MCU最终IDLE/NONE、flags=0x0150、急停和健康故障标志未锁定，CRC/ACK/丢帧/溢出0；问题是ROS会话级锁存，不能用MCU clear_fault服务代替恢复。STATUS恢复后锁存按既有设计保留。

同时EKF打印一次更新耗时0.257385724s。提示可能有Jetson调度/接收卡顿，现有低频日志不能区分固件STATUS发送间断、USB主机交付延迟和worker调度延迟，因此根因未关闭。当前diagnostics/chassis未包含host motion gate，IDLE健康摘要会掩盖主机锁存；此限制单独记录，不把它写为可运动证据。

保留300ms STATUS门控、200ms命令超时、有效IMU门控，不改/烧录固件、不调用校准、不自动清锁。在确认无cmd_vel发布者、车辆零速后显式停止并重建软件会话。恢复门控不等于超时根因修复。下一次运动前先完成运行负载下静止检查。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_measured_start_20261018_123118/rectangle_80x30_124217/status_timeout_excerpt.log、timeout_summary.json、recovery_precheck.json、localization.json/jsonl、capture.json/npz；完整base_ekf.log保留在父目录。

## 意外断电后手动恢复与60秒静止检查

用户说明误碰Jetson电源导致重启。此前软件恢复会话host_status_recovery_20261018_124518中断，已标记interrupted_by_host_power_loss.json，不将其未完成记录作为通过证据。矩形路线仍未执行，旧记录保留。

重启后实际检查：Jetson地址192.168.43.3，STM32与CP2102N雷达by-id均存在；启动前无底盘/建图ROS进程，相关服务inactive，无cmd_vel/map/odom/scan发布者。手动启动一份正式底盘/EKF、一份C1监督启动和一份新地图SLAM；未调用校准，未改固件、Flash或安全超时。

STM32 IMU RAW v2 flags=0x07，已恢复有效偏置，运动门控日志显示ready。新会话60秒轻量只读检查结果：

- IMU 6000帧（约100Hz）、轮反馈1200帧（20Hz）、EKF 3001帧（约50Hz）、扫描600帧（10Hz）；
- 四轮最大速度0，无非零速度命令，结束时cmd_vel无发布者；
- IMU Z积分+0.12621°，EKF yaw变化约+0.12525°，EKF位置保持原点；仅为本次启动后一分钟结果，不是长期漂移验收；
- IMU最大接收间隔20.81ms、扫描102.51ms；未出现STATUS timeout或运动禁止错误，日志持续报告MCU IDLE/NONE、轮速0；
- /odom仅rosdemo_ekf、/scan仅c1_supervisor、/map仅slam_toolbox各一个发布者。

本次启动与静止运行检查通过，恢复可继续测试的会话；此前STATUS超时根因仍未关闭，重启恢复门控不等于修复。继续保留300ms STATUS门控和200ms命令超时。下一步先确认地面起始标记与车体朝向，再记录低速矩形绕行；闭环、完整尺寸和重载定位均未通过验收，不启动自主导航。

新会话证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_after_power_restart_20261018_125123/lightweight_static_reboot.json、commands.json、restart.json、base_ekf.log、lidar.log、mapping.log。

## 重启后矩形路线实录：三次左转，未完成恢复原朝向

用户确认起点/朝向对齐、线缆余量充足、PC遥控退出后开始单一只读场景记录；实际记录约314.65s，包括准备与停车时间。用户报告完成但可能有误差，随后确认遥控已退出、车体保持原位。未重新校准或修改参数/固件，未发出自动运动指令。

非零cmd_vel分组为四段前进和三段左转，共七段，未记录第四次左转。各前进段以命令前约0.3s至下次命令前约0.3s（最后段到记录结束前0.5s）计算，包含停车收敛；轮速结果按JointState角位置、轮半径0.0325m和有效轮距0.395m重建，不能当作另一路直接录制的/wheel/odometry。SLAM采用扫描源时刻map→base_footprint TF。

| 前进段 | 计划(cm) | 编码器估计(cm) | EKF估计(cm) | SLAM估计(cm) |
| --- | --- | --- | --- | --- |
| 1 | 80 | 80.88 | 80.89 | 79.85 |
| 2 | 30 | 29.80 | 29.79 | 29.80 |
| 3 | 80 | 77.14 | 77.12 | 76.01 |
| 4 | 30 | 47.81 | 47.81 | 46.87 |

三次左转的轮速角度分别87.85°、88.51°、90.47°；IMU角速度积分约88.39°、85.88°、89.40°；EKF约88.42°、85.80°、89.41°；SLAM约85.61°、84.58°、89.42°。IMU本观察器仅保留接收时间，积分按接收间隔，不能写成源时间精确积分。

从首段运动前到本轮结束：编码器累计转角约272.51°、EKF276.10°、IMU276.16°、SLAM267.10°（均包含直行期间和停车期间的航向变化）。EKF估计末点距起点15.94cm，SLAM8.86cm；二者是算法自身起终点差，未经现场独立测量，不能认定实际回位误差或精度。末态EKF和SLAM朝向变化相差约9°，不能宣称完全一致；转向段SLAM估计平移约7–11cm也保留核对，暂不归因于滑移或算法误差。

扫描3123帧，初始5s后TF查询错误0，最大接收年龄约0.203s；四轮最终零速，最后速度命令零。底盘日志STATUS timeout=0、motion gate not ready=0，本轮未重现上次锁存。记录结束时PC遥控发布者尚在，用户随后明确确认已退出，两个时点不得混为一谈。

结论：完成本轮数据采集，可对照四段距离和三次转角；完整矩形闭环/尺寸验收、重载定位均仍未通过。不因遗漏第四次转向自动补转，也不据此调整轮距、轮径或固件；先请用户对照地面动作和标记。

证据：/home/jetson/rosdemo_jetson_ws/logs/acceptance/mapping_after_power_restart_20261018_125123/rectangle_retry_125428/，含capture.json、capture.npz（地图与扫描）、analysis.json、analyze_route.py、precheck.json、user_completion.json、configs/和versions.txt。根目录保留三份运行日志。

## 用户确认本轮建图通过，地图保存完成

用户在看到逐段数据后回复：“是的，测量非常正确，就按你这个测量的数据，可以验收”。据此将本轮局部低速手动建图运行检查记为**建图通过（本次场地、实际路线、用户现场确认）**，不再要求重复同一路线。确认依据为用户反馈和已有ROS记录，不将用户确认写成新增卷尺/角度真值测量。

实际路线仍为四段前进约80.9/29.8/77.1/47.8cm（编码器估计）、三次左转，未执行第四次左转。保留原始数据，不把路线改写成严格80×30cm矩形、360°回正或已证明算法回环约束；独立完整尺寸精度和长期性能未单独验收。此前STATUS超时根因仍开放，本轮没有复现。

在车辆零速、用户确认遥控已退出后保存本轮地图。读图节点发现阶段首次4s内TF尚未到达，未执行保存；等待TF可用后已取得当前地图位姿估计x=0.07319m、y=-0.05135m、yaw=-1.59879rad，仅用于后续不挪车重载的初始猜测，不作为真值。

2026-10-18 13:03（Asia/Shanghai）保存前缀：

`/home/jetson/rosdemo_maps/manual_accepted_v0184_20261018_130319`

- map_saver_cli返回0，保存189×304栅格、0.05m/格的PGM/YAML；
- /slam_toolbox/serialize_map返回result=0，保存.posegraph/.data；
- 四文件均非空，SHA-256及文件大小已记录于map_save/manifest.json，未覆盖已有地图；
- 地图文件保存通过。**重载定位：待验收**；持续运行：待验收；自主导航未启动。

保存命令与日志：同会话根目录map_save/commands.json、grid.log、posegraph.log、initial_pose.json、manifest.json。下一阶段仅切换SLAM建图节点到已保存位姿图的定位模式，保留唯一底盘/EKF/雷达，先静止检查再安排短距离定位回归，不接入Nav2。

## 保存地图重载：原位初始化与静止检查通过

用户同意进入重载定位。确认无cmd_vel发布者、轮速零、地图四文件哈希符合保存清单后，只停止原建图launch和async_slam_toolbox_node（3662/3663）。原先自建管理器会在任一launch结束时关闭全部子进程，因此仅退役该管理器（3571），保留具有独立会话的底盘launch3572/driver3592、EKF3594、雷达launch3630/driver3648；相关PID启动标识已校验并记录。不存在重复启动底盘、EKF或雷达。

新定位launch4251、localization_slam_toolbox_node4252从保存前缀manual_accepted_v0184_20261018_130319加载位姿图。使用未搬动车体时现有SLAM估计(x=0.07319m,y=-0.05135m,yaw=-1.59693rad)作初始猜测；此操作不等于任意未知位置的全局重定位。运行参数已核对mode=localization、use_sim_time=false、map_file_name为本轮文件。

静止只读采样60.22秒，PC用户确认“地图、激光和TF显示正常”：

- 扫描600帧，源频率10.009Hz，发现阶段5s后TF错误0，最大接收年龄约0.136s；
- 四轮速度和计数位置变化均0，无cmd_vel发布者/非零指令，STATUS timeout及主机运动禁止错误0；
- SLAM在发现阶段后约55s位置首尾差0.491cm、相对首点最大偏移0.647cm，yaw变化-0.227°、范围0.619°；
- EKF位置无变化、yaw变化+0.0584°；IMU按观察器接收时间积分约+0.0576°，不是源时间精确积分；
- 定位启动后的首个有效姿态与初始估计相差约0.292cm、-0.628°；只是估计间比较，不是绝对定位误差；
- /map、/odom、/scan各一个发布者；C++消息来源观察确认odom→base_footprint仅EKF，map→odom仅SLAM定位节点（SLAM另一TF端点未观测到变换）；
- 四个地图文件哈希未变。启动阶段出现一次队列满丢帧，随后日志未持续出现同类信息；Ceres线程数请求50被库限制到6，未据此推断故障或更改参数。

本小步结论：**原位重载及静止定位检查通过；重载后的运动定位仍待验收**。没有启动Nav2、没有修改安全超时或调用校准。下一步记录一次低速短距离前进/后退，之后再分别讨论持续运行和最终定位结论。

证据：同会话根目录reload_localization_130419/precheck.json、process_transition.json、command.json、localization.log、runtime_parameters.yaml、tf_sources.txt、static/capture.json、static/capture.npz、static_analysis.json、pc_visual_confirmation.json及configs/、versions.txt。

## 重载后的短距离往返：运行定位通过

用户完成一次前进、一次后退，并明确确认“运动、停车和RViz对齐都正常”。记录约67.50s，前进非零指令跨度3.285s，后退2.323s；两段时长实际不同，未按目标3s伪造相同位移。有效命令只有vx=±0.04m/s，无角速度命令。

| 动作 | 编码器估计(cm) | EKF估计(cm) | SLAM估计(cm) |
| --- | --- | --- | --- |
| 前进 | 14.63 | 14.61 | 14.10 |
| 后退 | 7.64 | 7.65 | 7.34 |

从前进前至结束，EKF位置净变化6.96cm、SLAM6.76cm，航向净变化分别-0.060°与+0.121°；末点尚未回到出发点，不将其写为回位误差，未做现场卷尺真值核对。轮速角度按JointState重建，IMU按观察器接收时间积分约-0.062°，不作精密源时间角度标定。

扫描673帧，最大接收年龄约0.123s；最终四轮零速、cmd_vel发布者0、底盘IDLE/NONE，STATUS超时与主机门控禁止均未出现。地图文件哈希未变。初始发现阶段后有两次观察器TF查询超前，发生于运动前约10.11s与32.19s，分别仅超前最新TF约0.58ms和1.26ms；保留错误记录，不写为TF错误0。定位节点未持续报告相应故障，用户无跳变反馈。已仅对只读观察器增加原扫描时刻的有界等待/重试，不替换成最新TF、不改变机器人TF或安全参数；原工具源码保存在本轮证据中。

结论：**重载定位通过（原位初始猜测、静止及本次短直线往返，用户现场确认）**。不覆盖未知位置全局定位、转向/长路线定位精度和温度长期性能。用户已同意下一步10分钟静止持续运行检查，目前正在采集，持续运行尚不提前判通过。

证据：同会话根目录reload_localization_130419/motion_forward_return/下capture.json、capture.npz、analysis.json、analyze_route.py、quality_notes.json、observer_source_at_capture.py、trial.json及user_completion.json。

## 600秒持续运行完成

用户同意保持静止10分钟，实际只读记录600.82s；6003帧扫描、60068帧IMU、30035帧EKF。SLAM发现阶段后约595s位置首尾差0.263cm、最大偏移0.953cm，yaw变化-0.102°/范围0.741°；EKF位置不变、yaw变化-0.500°/范围1.116°；IMU接收时间积分约-0.496°。四轮速度/关节位置变化0、无cmd_vel发布者和运动指令，STATUS超时0、运动禁止0，各核心进程未重启，地图文件哈希不变。

只读观察器对10帧源时刻TF查询各重试1次，最终失败0；未改变机器人TF。扫描最大接收间隔0.268s/接收年龄0.272s，源间隔0.201s，IMU最大接收间隔0.195s，均保留，不写成零抖动或零丢帧。12次资源快照中定位进程RSS约133MiB稳定；最高采到温度约48.6°C。

本次10分钟静止持续运行通过；以前的STATUS锁存根因尚未解决，不把未复现当成修复。用户已完成本阶段的手动建图、保存、原位重载及短距离定位检查；Nav2仍未启动。

证据：同会话根目录reload_localization_130419/continuous_600s/capture.json、capture.npz、continuous_analysis.json、runtime_health.jsonl、observer_source_at_capture.py、trial.json及相关脚本。正式分项判定见汇总报告。
