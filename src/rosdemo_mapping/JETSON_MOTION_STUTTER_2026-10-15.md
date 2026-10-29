# 地面运动对齐与顿挫排查

日期：2026-10-15，Asia/Shanghai。

用户完成 PC 遥控前进、后退、左转，随后明确澄清：
**没有可见的地图／激光偏离，但仍有行驶顿挫**。
因此地图运动对齐当前依据用户观察记录，不将顿挫混写为激光错位。

## 采样和直接原因

日志：`logs/mapping/motion_alignment_2026-10-15/`。
只读记录约 180.91 s，收到 2011 条 `/cmd_vel`、3606 条轮反馈。
没有由采样脚本发送运动指令。操作者使用 PC 图形遥控，目标 0.08 m/s、0.20 rad/s。

三段非零指令依次为前进、后退、左转。各长按段内部目标值保持不变，
没有旧终端键盘那种重复插入零速度的现象。
但后退／左转段存在 **8 个超过 200 ms 的收包间隔**，最长 **421.85 ms**；
之后多条控制包连续到达，表现为远端流量间断、积压后成批交付。

同一时段本机独立输入最大接收间隔：轮反馈约 60 ms、IMU 26 ms、
融合里程计 30 ms、激光 109 ms，持续正常。没有相同幅度的观察器全局停顿。
底盘源日志在长按段内部恰有 **7 次 motion gate issued STOP**，
分别对应约 200 ms 未收到新的控制包，随后新包到达又启动。
这说明本轮反复减速／重启的直接原因是遥控收包间断触发现有保护。
不能仅凭这个结论宣称电机闭环精度、所有形式的速度波动都已排除。

证据：`command_segments.json`、`driver_events.json`、`stutter_analysis.json`、
`stutter_evidence.png`。时间对齐使用融合里程计头时间戳与观察器时间的中位偏移。
底盘状态仅 IDLE/ACTIVE，runtime_fault、controller_fault 始终为 0，
结束四轮为零、无 `/cmd_vel` 发布者。
动作结束后曾有一条 EKF 更新慢日志；动作窗口内的实际里程计接收连续，
不以该条较晚日志替代控制包与 STOP 的直接时序证据。

## 无线链路检查和临时调整

Jetson 网卡 wlP1p1s0，192.168.43.3；PC 192.168.43.2。
Jetson 实际查询 `Power save: on`。
调整前 20 次 ping 全部收到，但 RTT min/avg/max=1.770/42.453/278.876 ms。

自动执行 `sudo -n iw ... set power_save off` 被系统要求密码，未执行成功。
用户随后在 Jetson 输入 sudo 密码执行，代理本机再次查询确认 off。
PC 没有安装 iw，用户所贴命令未改变 PC 设置。

只关闭 Jetson 省电后的 40 次 ping 全部收到，
RTT min/avg/max=1.791/7.131/44.480 ms，已有明显改善。
因而先保留 PC 设置，不要求为此安装额外工具。
这是一段短时网络对比，**实车顿挫是否消除仍待一次短动作验证**；
不能仅用 ping 取代实际 ROS 控制包与轮速验收。

实际命令（由用户在 Jetson 执行）：

```bash
sudo iw dev wlP1p1s0 set power_save off
iw dev wlP1p1s0 get power_save
```

此为运行时临时设置；本次未修改 NetworkManager 持久配置，重连／重启后需再查。
ROS 命令超时 200 ms、STATUS 超时 300 ms、STM32 和校准门控均保持原值。
参考：[Linux Wireless iw 文档](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)。

## 下一步

已在 `after_wifi/` 启动仅订阅控制包、轮反馈和底盘诊断的轻量观察器。
由用户在 PC 重新打开同一遥控窗口，先不按键等数秒，再只前进一次约 3 s、
松键停车、退出窗口。代理核对收包间隔、超时 STOP 和实际顿挫反馈。
没有要求重复整套启停／重启，也没有启动 Nav2、自动探索或系统自启。

## 后续实际结果：仅关闭 Jetson 省电仍未通过

用户反馈前几秒平顺，后面再次顿挫。`after_wifi/capture.json` 证实：
前进约 4 s 后控制包又出现 0.34–0.37 s 间断，长按段内共 10 次源日志 STOP。
因此不能以之前短时 ping 改善宣称遥控已恢复。
用户随后在 PC 安装 iw，实际输出从 **Power save: on** 变为 **off**；
这与第一次复测时 PC 尚未修改的状态不同。

目前不再请求重复开车，转为
[静止链路探针](../../docs/PC_LINK_PROBE.md)，分别记录 PC 发送与 Jetson 接收间隔。
独立域回环软件检查通过，真实两端 Wi-Fi 都 off 后的跨机结果待采集。
PC 不需要再次修改省电或重装 iw，Jetson 端底盘／SLAM 继续原进程。

## 两端关闭省电后的静止探针结果

PC 发 900 条，source_max_gap_ms=50.281918，源端发送稳定。
Jetson reliable 收 714、best_effort 收 706，两路最大接收间隔约 384 ms，
均有 35 段超过 200 ms。因此不能将此问题归结为键盘长按、某一种 DDS QoS，
也不能把关闭两端 Wi-Fi 省电记为问题已解决。
这里的缺失序号包括可能的 DDS 历史队列丢弃，尚不等同无线链路实际丢包率。
记录在 `link_probe_both_off/link_probe.json`、`concise_analysis.json`。

下一步已准备原生 UDP / 两类 DDS 同步对比，增加内核到包时间与接收循环停顿指标。
本机隔离域和回环验证已通过，实际跨机结果待采集；继续保持小车静止。

## 原生 UDP 实测结果与有线对比准备

上述跨机对比随后完成，run=`fef623a768cf4225a8f04ce80443437c`。
PC 发 900 条，最大发送间隔 50.205 ms。
原生 UDP 收到 898 条，内核到包最长间断 637.807 ms，23 段超过 200 ms；
用户态积压最大 17.730 ms，接收循环无超过 100 ms 的停顿。
两路 DDS 最大接收间隔分别 638.873 / 418.106 ms。
结论是网络交付间断在 ROS 之前已存在，具体无线部件责任尚未定位。
证据：`link_probe_udp_vs_dds/link_probe.json` 和 `concise_analysis.json`。

用户有网线，可用 PC 与 Jetson 直连。独立地址计划为 Jetson 192.168.77.3/24、
PC 192.168.77.2/24，保留 Wi-Fi、无默认网关、有线配置不自动连接。
`tools/pc/setup_direct_ethernet.sh` 已通过 Bash 语法和 Jetson 只打印计划检查，
尚未实际修改网络；当前有线网口 enP8p1s0 无 carrier。
两份 Fast DDS 接口配置已解析，通过 Jetson 独立域 177 的 2 秒本地加载和通信检查，
两路各 40/40，最长接收间隔约 58.04 ms。此项不是实际网线验收。
步骤见 `docs/DIRECT_ETHERNET.md`。目前未切换运行中的底盘、SLAM 或 PC RViz。

## 有线结果及当前无线短测

后续已完成真实有线 45 秒对比：三路各 900/900、无序号缺失、无超过 150 ms 间断；
DDS 最大接收间隔约 53.7 ms，原生 UDP 内核到包最大间隔约 50.3 ms。
证据 `link_probe_wired/link_probe.json`、`concise_analysis.json`。
与无线 637.8 ms 间断形成明确差异，但尚未执行有线实车行驶。

地图另存四文件后，实际节点曾重启到有线配置。用户因网线过短取消有线行驶，
已恢复实际节点到 Wi-Fi 接口配置，最新进程见 `logs/mapping/current_processes.json`。
只读运行检查通过、地图恢复且持续匹配，未发送运动、校准或清故障请求。
用户已确认现场可短测，安排原 PC 遥控 0.08 m/s 仅前进约 3 秒，松键停车、退出。
轻量观察器只订阅指令、轮反馈和诊断，日志在 `wifi_short_retest/`，等待该动作反馈。
当前不将网络原因已消除或实车平顺写成通过；停车超时保持原值。
