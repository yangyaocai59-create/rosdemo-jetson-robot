# PC / Jetson 静止 DDS 链路探针

用于遥控收包间断排查，程序不发布 `/cmd_vel`，不驱动车轮。
只发送 `/rosdemo/link_probe/reliable` 与 `/rosdemo/link_probe/best_effort`
两个 String 诊断话题，20 Hz、默认 45 s，包含序号与 PC 单调时钟发送时间。
Jetson 接收器记录接收时间，可区分 PC 发送变慢、网络交付间断及 QoS 差别。
两个机器的时钟无需同步；比较时间间隔，不把它解释为绝对单向延迟。

## Jetson 端（由代理启动）

在已有域 0 环境下：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
cd ~/rosdemo_jetson_ws
python3 tools/pc/link_probe_receiver.py --out <新的记录目录>
```

接收器发现两类完成消息后自动保存；输出目录若已有结果会拒绝覆盖。
不会更改底盘、SLAM、安装 TF 或超时参数。

## PC 端

先退出遥控窗口；RViz 保持打开，以保留实际观察时的网络负载。

```bash
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/tools/pc/pc_link_probe.py ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
/usr/bin/python3 ~/rosdemo_rviz/pc_link_probe.py
```

发现接收器后自动执行约 45 s，最后输出发送条数及最大发送间隔。
完成后回复“探针完成”，异常贴输出；此阶段不再操作车轮。

## 当前证据边界

2026-10-15：脚本已通过 Jetson 独立域 174、localhost_only=1 的 2 s 回环检查：
两类各 40/40 条、无序号跳跃、最大接收间隔约 50.5 ms。
回环验证只证明诊断程序可用，不代表 PC / Jetson 实际无线链路验收通过。

双方 Wi-Fi 省电均 off 的首轮跨机检查已执行：PC 连续发 900 条、
最大发送间隔 50.282 ms；Jetson DDS reliable / best_effort 分别收到 714 / 706 条，
最大接收间隔均约 384 ms。两种 QoS 都有 35 段超过 200 ms。
缺失序号可能包含 DDS history depth=1 的队列丢弃，不能直接写成无线丢包率；
收到的相邻序号若不连续，其源时间差也不能当成 PC 原始发包周期。
真实发包周期以发送者末尾的 `source_max_gap_ms` 为准。

## 原生 UDP 与 DDS 同步对比（已完成无线测试）

Jetson 接收器额外启用 `--udp-port 49501 --udp-bind 192.168.43.3`。
PC 重新复制更新的同名脚本，保持 RViz 打开、遥控退出，执行：

```bash
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/tools/pc/pc_link_probe.py ~/rosdemo_rviz/pc_link_probe.py
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
/usr/bin/python3 ~/rosdemo_rviz/pc_link_probe.py --udp-target 192.168.43.3
```

同一轮同一序号同时经两个 DDS 话题和原生 UDP 传输，仍然不发底盘速度。
Jetson 记录 UDP 内核接收时间（Linux SO_TIMESTAMPNS_NEW）、用户态处理积压、
接收循环停顿，避免把接收程序变慢误认作无线网络卡住。
此版已在独立域 176 和本机 127.0.0.1 验证，三路各 40/40、
原生 UDP 最大内核到包间隔约 51.8 ms、无循环超过 100 ms 的停顿。
跨机器对比已执行，输出在 `link_probe_udp_vs_dds/`：PC 发 900 条，
最大发送间隔 50.205 ms；Jetson reliable / best_effort / UDP 收到 772 / 756 / 898 条。
原生 UDP 内核到包最长间断 **637.807 ms**，共有 23 段超过 200 ms；
用户态最大处理积压 17.730 ms，接收循环没有超过 100 ms 的停顿。
因此间断已出现在 ROS 接收之前，不能只调整 DDS 或键盘来解决。
具体是 PC 无线驱动、热点、射频环境还是 Jetson 无线驱动，尚未区分。

用户已确认可用网线直连。下一步见 [有线直连对比](DIRECT_ETHERNET.md)，
先建立独立网段，再限定 DDS 接口做静止探针；不修改现有停车超时。

如果静止链路达到要求，后续只需一段有现场操作者的短动作确认物理顿挫，
不能单靠探针宣称电机运动已经平顺。
