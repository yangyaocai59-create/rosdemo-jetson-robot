# Jetson Nav2 TF 过滤警告排查（2026-10-18）

本轮只做静止、隔离速度输出的 Nav2 预览，不发送真实底盘速度，不校准、修改或烧录固件。

## 源码与判断更正

版本：slam_toolbox 2.6.10，Nav2 costmap 1.1.20，tf2_ros 0.25.24，robot_localization 3.5.4。

Humble 的 MessageFilter 在异步等待变换抛出异常时，统一使用 OutTheBack 原因；因此日志“the timestamp on the message is earlier than all the data in the transform cache”可能是等待超时，不能仅凭这条文字断定扫描时间过旧。源码：

- 本机 `/opt/ros/humble/include/tf2_ros/tf2_ros/message_filter.hpp` 的 `transformReadyCallback()`；
- [Nav2 1.1.20 obstacle_layer.cpp](https://github.com/ros-navigation/navigation2/blob/1.1.20/nav2_costmap_2d/plugins/obstacle_layer.cpp)：MessageFilter 构造时传入 costmap transform_tolerance，额外查询扫描时间后 0.05 秒；
- [SLAM Toolbox 2.6.10 slam_toolbox_common.cpp](https://github.com/SteveMacenski/slam_toolbox/blob/2.6.10/src/slam_toolbox_common.cpp)：TF 时间为 scan timestamp + transform_timeout。

前面对 SLAM transform_timeout=0 和 EKF transform_time_offset=-0.15 的推测未得到验证，已撤回；配置恢复为 SLAM 0.2、EKF 0.0。传感器原始时间戳不变。运行时 SetParameter 返回成功不一定代表此版本内部变量动态更新，因此重新启动了唯一定位节点，从启动配置恢复 SLAM 0.2。使用重启前地图位姿约 (0.332,0.240,-0.033) 初始化，保留原底盘、EKF、雷达。

## 受控对照

两轮各采集约60秒，均在约第5秒发送隔离预览目标，第15秒取消。动作输出仅到 `/navigation/cmd_vel_preview`，实际 `/cmd_vel` 发布者为0。详细日志和脚本：`logs/navigation/tf_review_20261018/`。

| 指标 | 原代价地图TF等待0.2秒 | 候选等待0.5秒 |
|---|---:|---:|
| 采集时长 | 60.002秒 | 60.005秒 |
| 扫描样本 | 582 | 599 |
| 最大本机接收间隔 | 0.199秒 | 0.119秒 |
| 最大扫描年龄 | 0.203秒 | 0.124秒 |
| TF时间回退 | 0 | 0 |
| 动作接受/取消 | 成功/CANCELED | 成功/CANCELED |
| 轮速位置起止 | (0,0)→(0,0) | (0,0)→(0,0) |
| TF过滤丢帧日志 | 4 | 0 |

丢帧计数来自各自 launch 日志；原配置4次均落在约60秒探针时间段中（绝对起止由动作日志减5秒近似），候选整个launch日志均为0。两轮雷达接收间隔也存在波动，所以结果支持“扩大TF等待窗口消除了本轮超时”，不等于证明所有调度延迟来源，亦不能证明长期不丢帧。

## 最终修改

- 仅全局、局部 costmap 的 transform_tolerance：0.2→0.5秒，重启生效；该参数也影响代价地图接受机器人位姿变换的时间容差。
- SLAM transform_timeout 仍0.2秒，EKF transform_time_offset仍0.0；未修改控制器/碰撞监控TF容差、底盘门控、停车区域、速度上限和雷达新鲜度守卫0.35秒。
- scan_cmd_vel_guard.py：退出后不向失效ROS上下文发布消息，重复SIGINT不再中断清理；不改变正常速度门控逻辑。

## 验收边界

本项通过的是静止与有规划负载的隔离预览。循环偶发未达20Hz的调度警告仍存在；运动时的 future extrapolation 尚未用新配置复测。下一步须先确认场地与PC RViz对齐，再进行一次低速短路线；尚不能宣称长路线、转弯、绕障及断流停车全部通过。

## 实车短目标回归（用户已确认全部正常）

预检查发现此前会话存在 STATUS 超时安全锁，RAW v2 最后样本停止在702180；未在锁定状态下发目标。保存证据后，仅重启底盘/EKF与定位，保留雷达，未校准/改写Flash。门控重新READY，RAW v2样本递增，61帧扫描停车区点数均为0后，发出相对当前车头前方0.4m同朝向目标。

- 动作状态 SUCCEEDED；轮速估算位移0.30853m，不能视为卷尺实测距离。
- 地图目标剩余0.09559m，符合当前0.10m位置容差；这不代表40cm精确停靠。
- 最高指令vx=0.08m/s、|wz|=0.0912rad/s；最终轮速及cmd_vel为0，底盘IDLE，无故障。
- 最大扫描接收间隔0.1024s，激光过滤丢帧0次。
- 控制器仍发生1次future extrapolation（等待0.2s后，所需时间仍比最新TF晚0.0312s）及1次控制循环未达频率；不能宣称TF问题全部解决。
- 用户确认运动平稳、自动停车及RViz对齐正常；实车Nav2随后退出，守卫正常退出。

证据目录：`logs/navigation/tf_motion_regression_20261018/`，包含旧会话证据、precheck.json、motion.jsonl、result.json、navigation_real.log和base_ekf.log。

针对剩余控制器查找超时，源码确认FollowPath.transform_tolerance独立传入tf_->transform等待，候选从0.2提高到0.35秒；其余速度、制动、雷达新鲜度和底盘门控保持原值。该候选单独进行隔离预览，运动验收不能沿用上面的0.2秒结果。

### 控制器0.35秒候选的隔离预览

60.035秒内连续3次预览目标均接受并取消（return_code=0、CANCELED），轮速位置起止相同，实际/cmd_vel发布者为0。TF过滤丢帧0次，future extrapolation 0次；仍有9次控制循环未达20Hz警告，可能涉及等待变换和调度，尚不能认定控制实时性通过。候选配置已保留，实车Nav2和预览均已停止。下一步只做同一短直线实车回归，不直接扩大路线或进入自动探索。结果：controller_preview_result.json。

## 控制器0.35秒实车对照

用户确认当前位置前方至少60cm空地、遥控退出和可现场停车后，停车区61帧点数均为0，RAW v2及IMU持续更新，保持同一底盘/EKF/雷达/定位会话，单次发出当前车头前方0.4m同向目标。未重复启动底盘或重校准。

| 指标 | 控制器等待0.2秒 | 控制器等待0.35秒 |
|---|---:|---:|
| NavigateToPose结果 | SUCCEEDED | SUCCEEDED |
| 轮速估算本段位移 | 0.30853m | 0.31249m |
| 地图位置剩余误差 | 0.09559m | 0.09136m |
| 峰值指令vx | 0.08m/s | 0.08m/s |
| 激光TF过滤丢帧 | 0 | 0 |
| 控制器future extrapolation | 1 | 0 |
| 未达到20Hz警告 | 1 | 7 |
| 有效行驶段内零速度指令样本 | 0 | 0 |
| 最终cmd_vel接收最大间隔 | 0.0774s | 0.0591s |
| 最终轮速及cmd_vel | 零 | 零 |

0.35秒对照动作成功且本次TF错误未复现。60cm现场空间是用户确认条件；位移为编码器估算、误差为SLAM地图估计，没有额外卷尺真值测量。未达到控制频率警告增加，仍需针对TF等待和调度进行专项检查，不据此宣称实时性或长路线全部通过。本轮最终速度话题无中途归零，但不能替代现场对平稳性的确认。Nav2已退出，/cmd_vel发布者为0，底盘IDLE。用户已确认本次运动平稳、自动停车正常、PC RViz地图与激光对齐。

本次原始速度、轮速、TF和目标事件保存于 `logs/navigation/tf_motion_regression_20261018/controller035_real/motion.jsonl`，结果在同目录 `result.json`，Nav2日志为 `navigation_real.log`。原第一轮固定输出的precheck被脚本第二次运行覆盖，原值由先前工具输出转录到 `precheck_original_transcript.json` 并注明来源，第二轮原始precheck保存在controller035_real目录。

### 本阶段确认

用户现场确认后，将控制器0.35秒配置标为“单次低速直线到达及停车通过”；本次未复现激光过滤与TF外推错误。保留局部/全局costmap 0.5秒、控制器0.35秒配置。7次控制循环频率警告仍作为待处理项，后续先静止分析计算耗时与TF等待，再决定是否进行转向/长路线，不自动追加运动目标。
