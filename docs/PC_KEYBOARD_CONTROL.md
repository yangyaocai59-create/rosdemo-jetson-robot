# PC 本地按住／松开式遥控

这份程序在 PC 的图形桌面运行，与 RViz 并排放置即可。
Jetson 继续运行底盘、EKF、雷达和 SLAM；PC 只需系统 ROS 2 Humble 和 pygame。

2026-10-15 排查发现：VSCode 远程终端中长按 i，旧键盘仍反复发布 0.06 / 0 m/s，
中间约 0.10–0.15 秒零速度。指令接收最大间隔约 60 ms，问题发生在按键输入／遥控逻辑侧。
原始数据位于 `logs/mapping/mapping_trial_2026-10-15_141815/keyboard_stream*.json`。

新程序读取 SDL 的真实按键状态，以独立 20 Hz 节奏发布指令，不要求终端重复发送字符。
松键在下一轮输入处理时发零速度；窗口失焦、关闭、k／空格、输入循环中断也会停车。
失焦、停车键或故障后，必须先放开运动键再按下，防止恢复焦点时自动继续运动。
ROS 底盘 200 ms 指令超时、300 ms STATUS 超时及 STM32 既有保护不变。

## PC 本地安装和运行

先退出旧终端键盘（k 停车、Ctrl+C），不要同时开两个控制器。
在 PC 桌面新开本地终端，提示符应是 PC 用户；不要 SSH 到 Jetson 运行此窗口。

```bash
sudo apt install python3-pygame
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_base/scripts/pc_keyboard_teleop.py ~/rosdemo_rviz/
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
/usr/bin/python3 ~/rosdemo_rviz/pc_keyboard_teleop.py
```

IP 示例为本次 Jetson 地址；更换网络后按实际地址替换。
PC 不需要复制 Jetson 的工作空间或 ARM64 构建产物。
PC 程序默认 0.06 m/s、0.20 rad/s，也可以在末尾添加参数：

```bash
--ros-args -p linear_speed_m_s:=0.06 -p angular_speed_rad_s:=0.20
```

2026-10-15 用户同意下一档短距离试运行：直线改为 0.08 m/s，转向仍 0.20 rad/s。
先 Esc 退出旧窗口，再在 PC 终端启动：

```bash
/usr/bin/python3 ~/rosdemo_rviz/pc_keyboard_teleop.py \
  --ros-args -p linear_speed_m_s:=0.08 -p angular_speed_rad_s:=0.20
```

这是试运行参数，不表示 0.08 m/s 的实车测试已经通过。
用户反馈窗口控制后仍有轻微顿挫；本次短记录未覆盖实际动作，原因仍待查。
后续启动 Nav2 实车模式前必须退出此窗口，不能与导航同时发布 `/cmd_vel`。

## 操作

- 等窗口完成连接，放开所有运动键，再点击遥控窗口使其获得焦点。
- 按住 i／上箭头前进，逗号／下箭头后退；j／左箭头左转，l／右箭头右转。
- 松开按键停车；k 或空格也停车，Esc／关闭窗口退出。
- 保持遥控窗口焦点，直接看旁边的 RViz；切换到其他窗口会停车。
- 窗口显示故障／等待底盘时先处理连接或底盘原因；本程序不自动清故障或校准。

程序拒绝在没有本地图形显示的终端启动；检测到另一个 `/cmd_vel` 发布者时停止退出。
它使用底盘诊断的新鲜度和状态作为附加门控；这不能代替底盘自己的 USB 与运动安全检查。

## 检查记录

已在 Jetson 构建安装脚本，离线检查覆盖持续长按无重复字符、20 Hz 心跳、松键、
停车键、失焦、输入循环延迟、故障恢复不自动复动、冲突按键、关闭退出停车和重复控制器。
图形接口与 ROS 接口使用测试替身，没有在 Jetson 启动窗口或发出实车运动指令。
PC 的真实桌面显示、按键行为和实车匀速效果需在本地完成一次短验证。

按键接口依据：[pygame.key 官方文档](https://www.pygame.org/docs/ref/key.html)。
