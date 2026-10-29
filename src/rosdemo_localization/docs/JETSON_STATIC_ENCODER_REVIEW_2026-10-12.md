# Jetson 静止编码器计数复查

日期：2026-10-12。状态：本机复查完成，本轮未复现；历史事件原因未确定。
最新安排：用户接受下位机工程师最终交付结论，明确不重复验证，结束本轮追加静止／运动复测。
本记录更新时未启动雷达、建图、导航或配置开机自启。
未修改或烧录 STM32 固件，未重启底盘、屏蔽小计数或更改轮径。

## 下位机最终交付已接受

用户提供并认可的[工程师最终交接原文](STM32_FINAL_HANDOFF_2026-10-12.md)已存档。
交付身份为 `0.13.3-usb-tx-burst-fix`、Build `Oct 12 2026 08:24:27`，MCU 为 STM32F407ZGT6。
本文将其作为已接受的下位机交付，证据来源明确为工程师测试；
不将 Windows 实板结果改写成本次 Jetson 亲测结果，不要求为接受交付重做相同测试或再次烧录。

接受的结论：SOF 时间／会话一致快照竞态修复与有界 USB TX 突发保障已交付，
协议 v1、编码器规则、运动及安全门控未改变；新版双路短／长行程后各静置 120 秒，
未观察到缺链路位、CRC／溢出／TX drop 增量或停稳后计数增长。
约 50 cm 行程来自编码器估算，仍不能替代外部距离标定。
历史 LF +4 根因未确定，保留为未复现的观察项，不改写为 USB 修复已解决编码器异常。
报告列出的新版 ROS 权限恢复、运动中 DTR／物理断链等未完成项维持“未测试”，
用户不要求本轮补测，因此不记为 PASS，也不再阻塞本轮交接整理。

实际 USB 已接回 Jetson，识别为 `0483:5740`，原 STM32 by-id 标识不变，
指向 `/dev/ttyACM0`，权限为 root:dialout 0660，jetson 已在 dialout 组。
本次连接检查没有启动底盘或发送运动指令。Jetson 仅收到说明，
未收到完整交付包、镜像或本次板上启动日志；镜像哈希／板上身份核验采信工程师交付说明，
不声称在 Jetson 进行了本地 SHA 校验或 Flash 回读。

后续仍保留校准门控、`(flags & 0x0150) == 0x0150` 判定和新指令要求；
不得因交付被接受而删除 0x0010、吞小计数或回放故障前速度。

## 本次实测

用户确认小车在地面静止、键盘退出，约 2 分钟内不碰车体和轮子。
原手动正式 launch 保持运行；底盘与 EKF 各一份。
运行图检查 `/cmd_vel` 发布者为空、`ownership_ok=true`，校准门控仍开启。
实际读取运行参数：1560 counts/revolution、轮径 0.065 m、有效轮距 0.395 m。

只读观测器增加 JointState 的轮关节位置、名称记录，不改变驱动或控制逻辑。
`WheelJointStateMapper` 的位置来自累计计数相对 USB 会话首帧的差值，
因此通过相邻位置差可以还原计数变化，不能将其直接当成绝对 MCU 计数。
观测工具 Python 语法检查通过，并在本次实际 ROS 数据中验证新字段。

实际执行：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=1
python3 tools/localization_observer.py --duration 120 --sensor-depth 200 \
  --checkpoint-seconds 30 --checkpoint-tail 1000 \
  --output logs/localization/static_encoder_review_2026-10-12/stationary.json
python3 tools/localization_runtime_check.py \
  --output logs/localization/static_encoder_review_2026-10-12/ownership.json
ros2 param get /rosdemo_base_driver wheels.counts_per_revolution
ros2 param get /rosdemo_base_driver geometry.wheel_diameter_m
ros2 param get /rosdemo_base_driver geometry.track_width_m
```

结果：

- 实际记录 120.003 秒；收到 2398 条轮速及轮关节反馈，约 20 Hz。
- 轮反馈时间戳严格递增、最大间隔约 50 ms；2398 条位置中四轮计数变化均为 0。
- 四轮最大角速度 0 rad/s；没有 `/cmd_vel` 消息。
- 原始与融合里程计的位置变化均为 `[0,0,0]` m。
- 底盘诊断全程 IDLE、请求速度为零、无底盘或控制器故障。
- CRC、协议版本／长度、ACK 拒绝、消息格式、MCU 溢出／发送丢帧均为零。
- 单一 `/odom`、校准门控与当前 vx/vy 约束参数正确，EKF 诊断正常。
- 本轮侧向速度方差最大约 0.0015774，没有再次失控。
- 融合偏航 +1.5243°，原始陀螺仪积分 +1.5269°；静止偏航残差仍存在。
- 既有 motor-bus monitor-only 提示仍在，不提供电池 SOC。

日志目录：`logs/localization/static_encoder_review_2026-10-12/`。
`stationary.jsonl` 保存逐条观测，`stationary.json` 保存完整汇总，
`encoder_analysis.json` 保存计数复查结果，`ownership.json` 保存图与参数，
`base_log_excerpt.log` 保存观测期间的原始底盘日志。
`metadata.json` 保存只读复测条件、开始时刻及原日志截取偏移。

## 历史事件及 ROS 源码核对

原事件发生在第一组 80 cm 后退停车后约 33 秒，用户确认没有碰过车体或轮子。
ROS header 约 `1791781847.765203`，底盘 launch 相邻日志：

```text
R4 WHEEL t=3833729 count=[-793,-832,-1134,-824] cps=[0,0,0,0]
R4 WHEEL t=3834729 count=[-789,-832,-1134,-824] cps=[0,0,0,0]
R4 STATUS ... state=IDLE(1) ... stop=EXPLICIT(2) flags=0x0150 requested=0mm/s,0mrad/s ... crc=0 rx_overflow=0 tx_drop=0
```

相邻每秒快照前后 cps 均为零，但逐帧 ROS 记录捕捉到期间的短暂非零轮速。
不能因此把每秒日志当作所有时刻速度均为零的证据。
第 0 轮增加 4 个计数；按当前 ROS 配置，其关节为 left_front_wheel_joint，
物理接线与固件轮序仍需工程师确认。

源码检查：

- `rosdemo_base/src/protocol_v1.cpp::decodeWheelState`：验证消息类型及 52 字节长度后，
  从偏移 `4+8*i` 读取有符号 64 位累计计数，偏移 `36+4*i` 读取有符号 32 位滤波 cps。
- `base_driver_node.cpp` 的 `R4 WHEEL` 日志直接打印 session 的已解析计数，
  位于里程计之外，不由 EKF 或积分位姿反推。
- `odometry.cpp::WheelOdometry::update`：用累计计数差积分位姿，用下位机滤波 cps 计算速度。
- `ros_messages.cpp::WheelJointStateMapper::makeMessage`：相对计数转为轮关节角度；
  轮速同样直接来自下位机 cps。
- 现有源码已有有符号／极值协议字段和轮关节映射检查；本次没有更改这些生产代码。

每计数轮缘距离 `pi*0.065/1560 = 0.000130899694 m`。
仅第 0 轮增加 4 个计数时，四轮均值给出车体中心距离约 0.1309 mm，
偏航变化约 −0.000662783 rad；两者与原始里程计实际变化一致。
未发现 ROS 积分凭空产生该事件的证据，但尚未保存原事件的完整 USB payload，
不能用源码核对替代下位机实际计数路径及电气检查。

后两组测距完成后，每秒日志中的计数 `[-845,-909,-1203,-858]`
连续约 1089.5 秒没有变化（1089 个快照），与本次逐帧复测相互补充。
这些历史快照不能排除两帧间先变化又恢复的瞬态。

## 结论与后续安排

本轮静止计数检查通过，没有复现历史异常；**历史问题未确认修复**。
没有证据证明出现了未请求的车体驱动，也没有依据将事件直接判为编码器噪声。
此前提交给下位机／电气侧的历史 4 计数排查请求见
[STM32 静止计数排查单](STM32_STATIC_ENCODER_HANDOFF_2026-10-12.md)。

直线三组实测的比例重复性仍不足，轮径保持原值；
静止偏航漂移也仍保留为限制，详见
[十分钟稳定性与测距记录](JETSON_STABILITY_10MIN_2026-10-12.md)。
已收到并接受上述工程师排查交付。按用户最新指示，本轮不追加相同测试；
保留距离重复性、偏航漂移和未解释计数事件为已记录限制，不随交付说明改写测量结果。
下一阶段沿用户已授权的流程开展独立域、静止、手动雷达验收，
先确认源码和交接文件，再本机编译及实际 USB 检查；安装 TF 等实测安装位姿后配置。
建图、导航、开机自启仍不属于该下一阶段。
