# 给STM32工程师：0.20.5自动行驶健康锁止核对

本轮只请求诊断，不要求直接改固件或重烧。参考提交4650556，版本由交付说明确认；ROS侧未改协议、轮距、IMU换算或门控。

原6×6m内自动续建，指令上限0.15m/s、0.40rad/s。独立约3m驶入通过，后续300秒候选启用75.231秒后STM32上报：

```text
t=4001488 state=FAULT(3) fault=HEALTH_MANAGER(5)
controller_fault=NONE(0) stop=FAULT(6) flags=0x01D0
requested=0mm/s,0mrad/s
```

ROS随即取消Nav2目标、发送STOP并保持会话锁止，最终指令与四轮为零。用户确认无碰撞、停车、RViz对齐。地图源龄未超过6秒门控，USB CRC/溢出/丢帧及IMU读取错误无异常。累计完成2个途经点，轮式估计9.068m；第三个目标取消。

故障前右侧低反馈值得核对：前1秒左右主机vx≈0.040m/s、wz≈-0.183rad/s，LF/LR/RF/RR反馈529/507/0/0cps。按0.395m有效轮距/65mm轮径/1560counts计算左右约582/29cps，但这不是MCU内部实际控制目标，未导出PWM。0.20.5参考源码的连续反馈保护覆盖很低轮速目标，因此需要区分组合行驶内侧轮静摩擦、控制器目标/PWM、真实卡滞和其他健康故障。

请优先核对并提供：

- `FaultManagerStatus.latched_faults`、`critical_stale_task_mask`、`latched_stalled_wheel_mask`、first/last_fault_ms、trip_count；确认具体触发子项。
- 若为反馈保护，提供触发轮、进入低反馈/恢复/锁止的时序、实际四轮目标cps、测量cps、PWM、NORMAL/PIVOT模式和保护计时；检查约1–100cps的内侧目标是否出现持续不足。
- 若为任务心跳，提供任务掩码及心跳年龄，不把总类HEALTH_MANAGER直接判为堵转。
- 说明如何在保持停车、不清故障、不复位的前提下读取上述锁存值。调试串口历史上出现过PIN RESET，本轮没有打开，避免丢失记录。

不要求放宽或关闭保护，也不要求修改轮距/IMU来消除现象。先确认根因，再决定最小修复与单项回归；不自动反复驾驶复现。

本地完整报告：[自动续建观察](STM32_V0205_AUTOMATIC_MAPPING_2026-10-25.md)。证据根目录`/home/jetson/rosdemo_jetson_ws/logs/navigation/v0205_auto_mapping_20261025_190831/`，重点`patrol/fault_excerpt.log`、`fault_raw_excerpt.log`、`fault_analysis.json`、`fault_window_quarter_second.csv`、`fault_window.jsonl`、`rosbag/`及完整frontend.log。日志包含1Hz RAW v2摘要与轮计数，ROS bag包含IMU/四轮/指令/地图/TF/诊断，不宣称是完整100Hz USB二进制抓包。

本说明目前保存于Jetson本地，未自动推送GitHub。旧版本及旧验收保留。
