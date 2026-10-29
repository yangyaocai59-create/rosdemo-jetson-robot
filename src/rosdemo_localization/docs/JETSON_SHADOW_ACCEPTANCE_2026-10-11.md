# Jetson 定位融合影子模式验收

本记录对应 Jetson 实际日志中的 2026-10-11 测试，不沿用旧电脑的验收结论。
完成包迁移、静止校准、静止融合和一轮地面前进／后退／左右转向检查。
结论：本次短时影子融合检查通过，正式切换尚未执行。

## 环境与源码构建

- Jetson Orin Nano Super 8 GB，Ubuntu 22.04.5、ROS 2 Humble、ARM64。
- 工作区 `/home/jetson/rosdemo_jetson_ws`，`rosdemo_localization` 源码已复制。
- 已安装 `ros-humble-robot-localization` 3.5.4；CMake 缓存和安装软链接均指向本机工作区。
- 使用系统 ROS 与本机源码构建，无电脑 build/install 或虚拟环境。

实际执行：

```bash
cd ~/rosdemo_jetson_ws
env -u AMENT_PREFIX_PATH -u COLCON_PREFIX_PATH -u CMAKE_PREFIX_PATH \
    -u PYTHONPATH -u LD_LIBRARY_PATH MAKEFLAGS=-j2 \
    XML_CATALOG_FILES="$PWD/tools/ros-package-schema/catalog.xml" \
    bash --noprofile --norc -c '
      source /opt/ros/humble/setup.bash
      source install/setup.bash
      colcon build --packages-select rosdemo_localization --symlink-install \
        --cmake-clean-cache --parallel-workers 2
      colcon test --packages-select rosdemo_localization --event-handlers console_direct+
      colcon test-result --test-result-base build/rosdemo_localization/test_results --verbose
    '
```

结果：构建成功，定位包 7 项检查通过。
清除继承的环境变量，是因为检测到先前工作区的路径残留。

迁移修正：安装资源排除 Python 缓存；正式启动文件向底盘转发必填 `device`；
systemd 模板调整为 Jetson 用户和路径，设备通过环境文件传入。
模板未安装、未启用，正式启动文件未运行。

## 启动和校准

首先读取 ROS 图：底盘、EKF 和 `/cmd_vel` 发布者均不存在；
确认 STM32 USB 路径后，只启动一次底盘。

每个测试终端先执行：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=1
```

终端 A，现有底盘：

```bash
ros2 launch rosdemo_base base_driver_release.launch.py \
  device:=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00
```

轮子架空、本体稳定，四轮反馈零速后，通过现有服务校准：

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```

校准前 IMU 标志 `0x05`：有效、已初始化，零偏未校准。
10 秒静止数据：平均 z 轴角速度 −0.0225005 rad/s，积分 −12.8918°。
服务返回 `success=True`，标志经历 `0x05 → 0x0D → 0x37`；
驱动重新同步 USB、发送 STOP、清除旧指令，并要求新的速度指令才能运动。
没有修改或烧录 STM32 固件。本次没有做断电零偏保持验收。

终端 B，仅启动已有影子 EKF：

```bash
ros2 launch rosdemo_localization ekf_shadow.launch.py
```

运行参数实测：`publish_tf=false`、`frequency=50`、`two_d_mode=true`、
`use_sim_time=false`；融合 `/odom` 的前向速度和 `/imu/data_raw` 的 z 轴角速度，
没有融合编码器积分位姿、IMU 姿态或加速度。
`imu_link` 的静态变换存在，模型当前假定 IMU 轴与底盘对齐；
最终传感器安装方向仍需按实物核对。

## 静止结果

校准后记录 60 秒，期间没有速度指令发布者，四轮反馈始终为零。

| 观测项 | 结果 |
| --- | --- |
| `/odom` | 1200 条，约 20.000 Hz，`odom → base_footprint` |
| `/imu/data_raw` | 5999 条，约 99.992 Hz，`imu_link` |
| `/odometry/filtered_shadow` | 3000 条，约 50.000 Hz，`odom → base_footprint` |
| 轮速与融合位置变化 | 均为 0 m |
| 陀螺仪积分 | −0.733672° |
| 融合偏航变化 | −0.738029° |
| 平均残余 z 轴角速度 | −0.000213536 rad/s |
| z 轴角速度标准差 | 0.000571517 rad/s |

IMU、EKF、USB 和遥测诊断正常；CRC、溢出、丢弃和时间戳倒退为零。
IMU 姿态协方差首项为 −1，当前没有有效姿态，配置正确地只使用角速度。

## 地面运动结果

操作者将车放到地面，自行使用键盘，依次前进、后退、左转、右转并停车。
操作者确认方向正确、运动平稳、停车正常。

终端 C 的实际命令：

```bash
ros2 run rosdemo_base rosdemo_safe_keyboard_teleop --ros-args \
  -p linear_speed_m_s:=0.04 -p angular_speed_rad_s:=0.38
```

按键为 `i` 前进、`,` 后退、`j` 左转、`l` 右转，`k` 停车。
按键重复开始前有短暂超时停车；持续时间以实际指令为准，未假定精确 2 秒。
分析窗口为同方向首条非零指令前 0.25 秒，到末条非零指令后 0.75 秒，
包含启动及停车反馈。每个方向中的短暂停车合并到同一试次。

| 动作 | 轮速路径长度 | 融合路径长度 | 轮速偏航变化 | 陀螺仪积分 | 融合偏航变化 |
| --- | --- | --- | --- | --- | --- |
| 前进 | 0.144251 m | 0.143590 m | −0.0190° | +0.1241° | +0.1306° |
| 后退 | 0.152335 m | 0.152376 m | −0.3513° | −0.8939° | −0.9151° |
| 左转 | 0.010963 m | 0.010069 m | +51.6741° | +49.3896° | +49.3505° |
| 右转 | 0.012010 m | 0.011269 m | −62.3449° | −64.0415° | −64.0711° |

前后行驶的轮速与融合路径差分别为 −0.662 mm、+0.042 mm；
左右转的融合角度与陀螺仪积分差分别为 −0.0391°、−0.0296°。
这里比较的是传感器与滤波器的一致性，不是卷尺或外部定位给出的真实距离精度。
转向时存在约 1 cm 的估计路径长度，未据此修改现有轮距或轮径。

240 秒记录整体频率约为轮速 19.999 Hz、IMU 99.832 Hz、EKF 49.958 Hz。
记录期间存在一次 IMU 时间戳间隔 110 ms、一次融合间隔 80 ms，
发生在运动结束后的静止段；EKF 诊断保持正常。持续负载下的时延与长时间稳定性
仍应单独验证，不能由这一轮短时检查推断。

底盘运动状态是 `ACTIVE(2)`，故障为 NONE，标志 `0x0171`；停车后 `IDLE(1)`、
标志 `0x0150`，请求速度与四轮反馈均为零。运动安全锁定和 CRC 错误未重现。

## 发布者与 TF

- `/odom` 唯一发布者仍是 `rosdemo_base_driver`。
- `/odometry/filtered_shadow` 唯一发布者是 `rosdemo_ekf_shadow`。
- 影子 EKF 注册了 `/tf` 端点，但 `publish_tf=false`；端点存在不等于发送变换。
- C++ 只读订阅按消息 GID 核实来源：10 秒内底盘发送 198 条
  `odom → base_footprint`，影子 EKF 发送 0 条变换；模型节点只发送轮关节变换。

测试结束后，两套测试 launch 均通过 SIGINT 正常退出；底盘退出时发送 STOP。
没有启动或安装正式融合服务。

## 发现并修正的诊断问题

地面记录中 `rosdemo_base/chassis` 在正常 `ACTIVE` 运动时显示 ERROR。
源码仍沿用了只读测试阶段“任何运动都异常”的判定；实际状态无故障，驱动未锁定。

修正 `rosdemo_base/src/ros_messages.cpp`：正常 ACTIVE 不再误报，
运行故障、控制器故障、FAULT／ESTOP／未知状态和非 ACTIVE 状态的非零请求
仍按 ERROR 报告。没有修改速度控制、超时停车、串口锁或运动安全门限。

新增回归覆盖正常 ACTIVE、运行故障、控制器故障、IDLE 携带非零请求。
本机重新构建底盘并执行其完整检查：71 个 C++ 用例、12 个键盘 Python 用例，
以及格式、静态检查和包清单检查通过，CTest 的 17 项检查全部通过。
本轮实车运动数据采自修正前的进程；修正后的 ACTIVE 诊断已由回归用例验证，
没有把未重做的运动测试计作新的实车验收。

## 记录和后续

工作区 `logs/localization/` 保存启动日志、服务返回、运行参数、原始 JSONL 和摘要：
`pre_calibration.json`、`stationary_shadow.json`、`ground_motion_shadow.json`、
`ground_motion_comparison.json`、`tf_sources.log`、`diagnostics_test.log`。
只读采集工具为工作区 `tools/localization_observer.py`，例如：

```bash
python3 ~/rosdemo_jetson_ws/tools/localization_observer.py --duration 60 \
  --output ~/rosdemo_jetson_ws/logs/localization/stationary_repeat.json
```

下一阶段讨论正式切换：先关闭现有底盘、影子 EKF 和旧服务，再由
`localized_base_release.launch.py` 启动一次底盘与正式 EKF。
确认原始轮速仅在 `/wheel/odometry`，`/odom` 唯一发布者是正式 EKF，
底盘 `publish_tf=false`，正式 EKF 独占 `odom → base_footprint`；
随后重新检查校准状态、静止漂移和停车。正式切换是独立步骤，本轮未执行。

当前局限：陀螺仪静止偏航漂移约 0.74°/分钟，没有绝对航向观测；
地面距离标定、较长时间运行、带 SLAM／导航负载的时延、断电校准保持仍待验证。
电源诊断的 WARN 表示母线监测模式和 SOC 不可用，不是已确定的欠压故障。
