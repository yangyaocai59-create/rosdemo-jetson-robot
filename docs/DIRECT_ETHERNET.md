# PC 与 Jetson 有线直连对比

**静止有线探针已通过；用户因网线过短取消有线行驶，现已恢复 Wi-Fi ROS 节点。**
有线静止测试使用 DHCP 地址：Jetson 10.42.0.164、PC 10.42.0.1。
下面 .77 静态配置为原计划，当前不再执行。Fast DDS 两份 XML 已改为实际 .42 地址。
DHCP 地址将来若改变，必须重新核对并更新 XML，不能沿用旧地址。

2026-10-15。目的：对比无线交付间断，先静止验证链路，不发送运动指令。
已知无线原生 UDP 内核到包最长间断 637.807 ms，发送端最大间隔 50.205 ms。
关闭两端 Wi-Fi 省电后仍未解决。具体无线部件责任尚未定位。

## 第一步：插线并设置独立地址

PC 与 Jetson 用网线直接相连，遥控窗口退出、小车保持停止。
Wi-Fi 保留，既有 SSH 继续使用 192.168.43.3。

Jetson 端（jetson@yahboom，本机或 SSH 终端）：

```bash
bash ~/rosdemo_jetson_ws/tools/pc/setup_direct_ethernet.sh jetson
```

PC 端（yang@yang-Dell-G15-5511，本地终端）：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/tools/pc/setup_direct_ethernet.sh ~/rosdemo_rviz/
bash ~/rosdemo_rviz/setup_direct_ethernet.sh pc
```

脚本分别要求本机 sudo 密码，只配置项目专用有线连接。
Jetson 网口 enP8p1s0，地址 192.168.77.3/24；PC 自动识别物理有线网口，
地址 192.168.77.2/24。若有多个候选网口会停止并要求指定，不猜测接口。
遇到网段冲突或有线网口已有其他 IPv4 地址会停止，不覆盖现有配置。
两端均不设置默认网关或 DNS，不重启 NetworkManager，不断开 Wi-Fi。
项目配置 connection.autoconnect=no，本阶段手动使用。
第一端 ping 不通是另一端尚未配置时的预期现象；两端完成后再确认互通。

## 第二步：静止探针，待第一步完成后安排

检查有线路由、双方可达，再使用 `tools/network/fastdds_direct_jetson.xml`
与 `fastdds_direct_pc.xml`，通过 `FASTRTPS_DEFAULT_PROFILES_FILE` 分别传给新建探针。
它们将 UDP 接口限制为对应有线 IPv4 与 127.0.0.1，同时保留同机 SHM。
PC 探针的原生 UDP 目标应为 192.168.77.3；Jetson 接收器绑定同一地址。
两端继续统一域 0、ROS_LOCALHOST_ONLY=0、rmw_fastrtps_cpp。

仅插线不会证明既有 DDS 参与者已切换；当前运行的底盘、SLAM、RViz 保持原状态，
后续切换前要保存地图，并安排受控重启与唯一发布者检查。
先取得静止探针结果，再决定一次短动作复核，不连续要求整套运动回归。
不延长 ROS/STM32 停车超时，不启动 Nav2 或自动探索。

有线对比用于定位和验证，不代表移动小车以后必须拖网线。

## 配置准备验证与当前边界

脚本 Bash 语法及 Jetson `--print-plan` 检查通过，未实际执行网络变更。
XML 解析通过；独立 ROS 域 177、本机 2 秒通信两路各 40/40，无 XML 加载错误。
真实直连通信、PC 自动识别网口和实际运动平顺性尚待验证。

参考：[Fast DDS 2.6 接口白名单](https://fast-dds.docs.eprosima.com/en/v2.6.11/fastdds/transport/whitelist.html)。

## 实际插线后发现：先使用现有 DHCP 链路

用户执行 Jetson 配置脚本时，预检发现其他地址 10.42.0.164，因此退出，未覆盖网络。
本机复查：enP8p1s0 已连接 `Wired connection 1`，从 10.42.0.1 DHCP 获取
10.42.0.164/24，同时获得该网关和 DNS；Wi-Fi 192.168.43.3 仍保持连接。
有线默认路由 metric 100，Wi-Fi 默认路由 metric 600；默认路由变化来自已有
DHCP 连接，不是项目脚本修改。原来“Wi-Fi 仍承载默认路由”的计划尚未实际成立。

绑定 enP8p1s0 向 10.42.0.1 ping 五次全部收到，RTT 0.168–0.275 ms；
`ip -4 route get 10.42.0.1` 确认为 enP8p1s0、源 10.42.0.164。
这只确认短时有线可达，不代表 DDS 或运动已通过。
PC 随后提供实际输出：enp4s0=10.42.0.1/24，Wi-Fi wlp0s20f3=192.168.43.2/24，
另有 FlClash 虚拟接口 28.0.0.1/30。有线两端地址已确认。

当前暂停第一步的两端静态地址脚本，不需要为继续检查而强制切到 192.168.77 网段。
已按实际地址更新 DDS 接口配置，准备执行静止对比。
原 .77 网段未实际应用；底盘、SLAM 未因此重启。

## 当前实际探针命令

Jetson 接收器由代理在清理过的系统 ROS 环境启动：域 0、localhost_only=0、
rmw_fastrtps_cpp，FASTRTPS_DEFAULT_PROFILES_FILE 指向项目的
`tools/network/fastdds_direct_jetson.xml`，原生 UDP 绑定 10.42.0.164:49501。
记录目录 `logs/mapping/motion_alignment_2026-10-15/link_probe_wired/`。

PC 端（本地终端，遥控退出、RViz 保持原状态）：

```bash
scp jetson@10.42.0.164:/home/jetson/rosdemo_jetson_ws/tools/network/fastdds_direct_pc.xml ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ip -4 route get 10.42.0.164
FASTRTPS_DEFAULT_PROFILES_FILE="$HOME/rosdemo_rviz/fastdds_direct_pc.xml" /usr/bin/python3 ~/rosdemo_rviz/pc_link_probe.py --udp-target 10.42.0.164
```

同一轮发送两类 DDS 和原生 UDP 45 秒，不发送底盘速度。
路由查询用于确认 PC 到 Jetson 的路径，避免将虚拟网卡路径误记为直连。
既有 RViz 与底盘/SLAM 参与者仍使用原环境，本轮仅为新探针限定有线接口，
没有宣称所有 ROS 流量已经切到有线，也没有宣称顿挫已解决。

## 实际结果与用户取消有线行驶

run=`9f8dea12769841ec96ac5a8b3911b409`，45 秒、900 条，PC 最大发送间隔 50.210 ms。
两路 DDS 和原生 UDP 均收到 900/900，序号缺失零、超过 150 ms 间隔零。
DDS reliable / best_effort 最大接收间隔 53.682 / 53.397 ms；
原生 UDP 内核到包最大间隔 50.268 ms。证据在 `link_probe_wired/`。
这只通过静止通信对比，不等同实际驾驶顿挫消除。

随后地图四文件已备份到 `/home/jetson/rosdemo_maps/before_wired_switch_2026-10-15_163011.*`，
并开始切换实际 ROS 节点。用户中断并说明网线过短，要求先用无线短测。
因此相关节点又受控恢复为 `tools/network/fastdds_wifi_jetson.xml`（仅 Wi-Fi 与回环）。
当前 PID 索引 `logs/mapping/current_processes.json`；无需执行有线启动脚本。
Wi-Fi 恢复后底盘 active、IMU flags=0x07、无故障、请求零、轮速零，
`/odom` 唯一发布者和校准门控检查通过；地图/扫描/匹配持续输出。
恢复地图车体位置与保存值相差约 1.51 cm、航向约 0.116°，非地图精度验收。

恢复服务本身返回，记录脚本将空响应误当成含 filename 字段，随后报 AttributeError；
已修正记录代码，没有为此再重复重启。状态结论来自独立的 `wifi_return/runtime_after.json`
与 `map_restore_check.json`。最初有线 SLAM 在退出时发生 Karto 异常并被 launch 强制终止，
原始日志在 `wired_switch/mapping.log`；地图备份保留，不把该次退出写成正常关闭。
当前 Wi-Fi SLAM 正常运行。待用户一次短动作，记录在 `wifi_short_retest/`。
