# 自动探索暂停后的单次清锁与短转回归

日期：2026-10-23。结论：**一次清锁和一次短左转的启停回归通过；完整自动探索续建尚未通过。**

## 执行范围

用户明确授权一次既有清故障服务及最长3秒、最高0.40rad/s左转。没有重新校准、复位、打开CH340、修改或烧录固件，没有重复启动底盘或开启自主探索。

1. 前检：探索暂停，真实/cmd_vel无发布者，四轮速度0；STM32为FAULT/HEALTH_MANAGER(5)，USB、遥测、IMU正常。
2. 仅调用一次`/rosdemo_base_driver/clear_fault`（std_srvs/Trigger）。返回success=true，USB会话重建后STATUS恢复IDLE、fault=NONE、flags=0x0150，IMU偏置有效。
3. 第一段记录工具在汇总空话题列表时发生IndexError，尚未创建运动发布器或发送运动指令。修正Monitor.summary跳过空列表，保留异常记录。后续脚本不包含清锁调用，并使用独立运动尝试标记，没有重复清锁。
4. 一次构造的纯左转目标进入现有链路：`cmd_vel_raw → velocity_smoother → collision_monitor → scan_cmd_vel_guard → preview → 有界临时转发 → /cmd_vel`。探索全程暂停，未发送导航目标。真实/cmd_vel仅有临时转发一个发布者。
5. 指令窗口2.95075秒，原始目标前2.3秒为+0.40rad/s，随后请求0以留出减速时间；必经平滑器角加速度0.6rad/s²、角减速度0.8rad/s²，最终命令峰值0.40rad/s、线速度始终0。窗口结束显式发0，随后删除临时发布器并观察6秒。
6. 用户确认：左转连续、停车正常。

## 实测结果

| 项目 | 记录 |
|---|---|
| 清锁服务调用次数 / 运动次数 | 1 / 1 |
| 最终底盘 | IDLE，runtime_fault=0、controller_fault=0，health_fault_latched=false |
| 最终四轮速度 | 全部0 |
| 最终真实/cmd_vel发布者 | 0 |
| IMU角速度积分 | +61.72°（工程参考，无外部角度测量） |
| 轮式里程计角度增量 | +54.52° |
| EKF航向增量 | +61.70° |
| 命令角度积分 | 约+50.70°（离散发送间隔积分，仅作对照） |
| 实测IMU角速度峰值 | 约0.678rad/s；0.40是命令上限，不能宣称实测速度也不超过0.40 |
| USB协议 | 主机/MCU CRC、长度/版本错误、ACK拒绝、接收溢出、发送丢弃均0 |
| 激光/轮反馈/IMU接收平均频率 | 约10.03 / 20.00 / 98.09Hz |
| ROS bag | 两段SQLite quick_check均ok，metadata齐全 |

轮式转角与IMU差异继续保留，不据此修改有效轮距或IMU、不硬编码补偿。命令/实际角速度也存在差异，本次仅证明该启动/停车序列没有重现健康锁，不证明角度或速度跟踪精度。

本段没有TF外推ERROR；全局代价地图仍有扫描缓存告警，最长报告0.94秒未更新，而独立观察者/scan最大接收间隔约0.238秒。两者反映不同消费者的处理情况，不能把独立订阅有数据当作代价地图始终新鲜。保留告警，不将短转升级为自主探索验收。

## 证据与当前状态

证据目录：`logs/exploration/setup_20261023_184336/fault_clear_left3s/`。

- `clear_attempt.json`、`clear_response.json`：唯一清锁尝试与响应。
- 第一段`trial.jsonl`、`run.log`、`bag/`：清锁及记录工具异常；重新索引补齐metadata，原SQLite保留。
- `run_motion_only.py`、`motion_only/motion_attempt.json`、`motion_only/result.json`、`motion_only/analysis.json`、`motion_only/trial.jsonl`、`motion_only/bag/`：唯一运动尝试和完整链路。
- `launch_motion_excerpt.log`：测试时段日志，含告警。
- `post_turn_estimated_pose.json`：停车后map下估计位姿，仅供维护参考，不是经重载定位验收的检查点。

当前底盘健康停车，探索仍为隔离预览/暂停状态，真实/cmd_vel无发布者。历史地图和冻结证据包未覆盖。此前位姿图是短转前快照，不能把旧停车朝向当作现在朝向恢复。旧检查点哈希不匹配问题仍保留。

下一步先静止核对全局代价地图扫描缓存与TF处理情况，再安排下一段有界探索。不得把本次构造目标当作RPP实车控制或完整3分钟探索通过。
