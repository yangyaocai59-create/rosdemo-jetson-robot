# STM32 v0.18.4 ROS 兼容性检查

日期：2026-10-18，Asia/Shanghai。

## 结果

协议和 ROS 数据路径兼容：USB CDC v1、STATUS `0x81`、WHEEL `0x82`、RAW v2 `0x86` 均可正常解析；WHEEL约20Hz、IMU约100Hz、STATUS约10Hz；CRC、版本、长度、ACK、畸形帧、时间回退、MCU overflow/TX drop均为0。Jetson工作空间 `rosdemo_base` 和 `rosdemo_localization` 本机编译通过。

但是当前会话 IMU 不满足运动门控：诊断为 `gyro_bias_valid=false`，RAW v2 flags为`0x05`，bias_milli_raw为 `[0,0,0]`。只读静止约25秒，ROS IMU Z积分约 **53.86°**，不能开始键盘或真实车辆运动测试。全程未发送非零`/cmd_vel`，未调用校准服务，未写Flash，未烧录固件。

## v0.18.4 变更的 ROS 影响

固件内部轮速采样/控制由10ms改为20ms、PI/斜率/动态breakaway改变；USB协议、编码器字段、IMU RAW v2、ESTOP和安全逻辑保持不变。ROS继续按每个WHEEL样本的累计计数与filtered_counts_per_second计算轮速和里程计，无需改协议解码。轮距和轮径仍暂用 `0.395 m` / `0.065 m`，不因固件更新自动修改。

## 下一步门控

先确认v0.18.4是否恢复了有效偏置记录。若工程师确认该版本要求显式校准，则需用户明确同意后，在小车静止、无人触碰条件下执行一次现有校准服务，再重复只读静止测试；测试必须看到flags含有效bias、diagnostic `gyro_bias_valid=true`，并且静止残余回到预定门槛后，才进入`/cmd_vel`低速前进/后退、WHEEL反馈和里程计验证。

证据目录：`/home/jetson/rosdemo_jetson_ws/logs/acceptance/v0184_ros_readonly_compat_20261018_112123`。
