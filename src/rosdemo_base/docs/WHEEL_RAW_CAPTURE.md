# 原始四轮反馈逐帧记录

2026-10-23 增加可选参数 `wheel.raw_capture_path`，默认空字符串（关闭）。
它记录解码后的 USB `0x82` 四轮反馈，不改变计数、速度、里程计、命令或安全门控。

需要取证时，在本次独立参数文件的 `rosdemo_base_driver.ros__parameters` 下指定：

```yaml
wheel.raw_capture_path: /absolute/path/to/a/new/wheel_samples.jsonl
```

路径必须是不存在的新文件，父目录必须可写。不要重复使用上一轮路径；驱动配置阶段会拒绝覆盖。
本参数不能替代底盘 release launch 的其他配置，也不要为开启记录重复启动底盘。
记录与 ROS 输出在同一输出线程执行，写入失败进入现有输出故障保护；正常停车、关闭驱动后再分析完整文件。

每行是一个 JSON 对象：

```json
{"reception_ns":1792751149611347458,"stamp_ns":1792751149592665587,"sample_time_ms":2539122,"counts":[34,-1,0,-18],"filtered_cps":[0,0,0,0],"published":true}
```

| 字段 | 含义 |
|---|---|
| `reception_ns` | 主机接收时间，纳秒 |
| `stamp_ns` | 与本帧 ROS 输出相同的时间戳；未发布的重复帧为 0 |
| `sample_time_ms` | STM32 反馈的采样时间，毫秒 |
| `counts` | LF、LR、RF、RR 有符号累计计数，单位 count |
| `filtered_cps` | 同样顺序的滤波速度，单位 count/s |
| `published` | 是否通过现有时间戳去重并进入正常 ROS 发布流程 |

这里的“原始计数”指 MCU USB 协议传输的方向归一化累计编码器计数，不是 TIM 寄存器原值。
Python 可用整数无损读取有符号 int64；不要先把计数转为浮点再求差。
分析里程计时用累计计数差；`filtered_cps` 用于核对瞬时速度，不能再次积分并叠加到计数里程计。
IMU 的独立记录参数仍为 `imu.raw_capture_path`，RAW v2 每样本使用当时上报的 `bias_milli_raw`。

本机验证记录见工作空间 `docs/JETSON_V0191_ROS_DRIVER_AUDIT_2026-10-23.md`。
