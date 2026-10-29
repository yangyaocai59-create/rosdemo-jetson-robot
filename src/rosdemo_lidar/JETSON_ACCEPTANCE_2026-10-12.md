# Jetson RPLIDAR C1 独立验收

2026-10-13 补充：实物前方／右侧方向检查已通过，暂定安装 TF 已配置并验证。
雷达独立接入检查完成；平移外参仍为用户认可的暂定值。
随后同日完成 [正式定位与雷达静止联调](JETSON_INTEGRATED_ACCEPTANCE_2026-10-13.md)。
详见 [安装及方向检查记录](JETSON_MOUNTING_2026-10-13.md)。下文保留 10 月 12 日当时的结果。

日期：2026-10-12，Asia/Shanghai。状态：本机构建、扫描数据、墙面距离一致性、
一次物理 USB 拔插恢复及正常退出检查通过；实物角度方向尚未测试，总体验收部分通过。
本阶段域 97、localhost-only，手动启动雷达，无底盘、安装 TF、SLAM、Nav2 或自启。
STM32 最终交付按用户要求采信工程师结果，本阶段不重复固件或车辆运动测试。

## 源码与本机依赖

已先确认文件齐全，再阅读 `/home/jetson/JETSON_LIDAR_HANDOFF.md`：

- `/home/jetson/rosdemo_jetson_ws/src/sllidar_ros2`：package.xml、CMakeLists.txt、sdk/、驱动源码齐全。
- `/home/jetson/rosdemo_jetson_ws/src/rosdemo_lidar`：package.xml、setup.py、setup.cfg、resource、launch、Python 模块与测试齐全。
- `rosdemo_lidar` 为 ament_python 包，无 CMakeLists.txt 正常。
- 两包构建前工作区没有它们的 build/install 目录；本机创建新构建产物，未沿用电脑产物或虚拟环境。

`rosdep check` 报索引尚未初始化，原文保存为 `rosdep_check.log`。
未因这个工具配置问题安装新软件。通过实际 Python 模块导入及 CMake 构建，
确认 ROS、消息、launch、ament_index、pytest 和两种 colcon 构建类型可用。

执行：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
rosdep check --from-paths src/sllidar_ros2 src/rosdemo_lidar \
  --ignore-src --rosdistro humble
colcon build --packages-select sllidar_ros2 rosdemo_lidar \
  --symlink-install --parallel-workers 2 --cmake-clean-cache \
  --cmake-args -DCMAKE_BUILD_TYPE=Release
source install/setup.bash
colcon test --packages-select rosdemo_lidar
colcon test-result --test-result-base build/rosdemo_lidar --verbose
ros2 pkg prefix sllidar_ros2
ros2 pkg prefix rosdemo_lidar
ros2 pkg executables sllidar_ros2
ros2 pkg executables rosdemo_lidar
file -L install/sllidar_ros2/lib/sllidar_ros2/sllidar_node
```

实际构建设置 `CMAKE_BUILD_PARALLEL_LEVEL=2`，从清理后的 shell 环境只加载系统 ROS 开始。
结果：两包成功，约 28.8 秒；71 项测试，0 errors、0 failures、0 skipped。
官方 SDK 存在 `-Wpedantic` 零长度数组等编译警告，保留原始日志，没有修改官方源码。
`sllidar_node` 为 ARM aarch64 ELF，两个包 prefix 都在本 Jetson 的 install/。
可执行文件为 sllidar_node、sllidar_client、c1_supervisor。

## 实际 USB 身份与访问权限

雷达适配器：`10c4:ea60` Silicon Labs CP2102N，实际路径：

```text
/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

当前指向 `/dev/ttyUSB0`，root:dialout、0660；jetson 已在 dialout 组，实际读写权限检查通过。
底盘是独立的 `0483:5740` STM32 Virtual ComPort，原 by-id 指向 `/dev/ttyACM0`。
没有更改权限或打开底盘串口。

设备元数据保存于 `device.json`、`udev_before.txt`。
驱动实际查询雷达 S/N=`DE8CE18DC2E699D7C89792F4242F416F`，Firmware=1.02，Hardware Rev=18，health=OK。
这是雷达自身版本，与 STM32 0.13.3 无关。

## 独立启动与只读观测

启动前域 97 无其他节点。实际执行：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=97 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
ros2 launch --noninteractive rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

仅启动这一份 launch；监督器管理 `/c1_driver/c1`，没有另行启动官方驱动。
460800、Standard、inverted=false、angle_compensate=true、scan_frequency=10.0。
进程及串口检查确认只有该子进程持有雷达串口。
`/scan` 唯一发布者 `/c1_supervisor`，私有 `/_c1_raw_scan` 唯一发布者 `/c1_driver/c1`。
域内 `/cmd_vel`、`/tf`、`/tf_static` 发布者为空。

工具 `tools/lidar_observer.py` 只订阅原始／转发扫描与诊断，并检查设备存在性和图信息。
原始消息与转发消息使用全 LaserScan 字段摘要按源时间戳匹配，
不以重新序列化后的 CDR 字节作一致性声明。
逐帧 JSONL 保存 ranges、intensities，非有限距离在记录文件中表示为 null，
字段一致性摘要仍对原始 ROS 消息计算，不改变发布数据。

首段 baseline 共 647 帧，约 64.6 秒，源时间戳频率 10.0066 Hz，严格递增。
新鲜度中位数 0.1069 秒、最大 0.1098 秒，frame_id=laser。
每帧 720 点，角度 −pi～+pi，增量为正、约 0.5007°。
公布距离范围 0.05～16 m，最少 572 个有限且在范围内的点，没有 NaN 距离。
无返回的无限距离允许存在；上述只验证消息和距离数据可用，不代表外部测距精度已验收。
诊断 RUNNING、healthy=True、generation=1；无拒绝扫描或强制回收。

## 实物检查结果

1. 固定平面目标：用户确认从扫描中心到目标正面为 80 cm，位于 USB 接口对面。
   对应扫描角度在 ±180° 附近。30 帧扫描中取逐角度中位数，选 |angle|≥155° 的
   0.70～0.95 m 点，用平面最小方差方向拟合；100 点的垂直距离约 0.801377 m，
   平面拟合 RMS 约 2.71 mm。与实测距离一致，原点／人工读数误差未量化，
   不宣称毫米级绝对精度已标定。结果保存于 `distance_check.json`。
2. 用户确认原目标为不能移动的墙面，没有完成可移动目标的初始／逆时针位置操作。
   `target_ccw`、`book_initial` 只是观测阶段标签，不能当作这些实物动作已经执行的证据。
   角度字段增量为正，但实物角度方向仍未测，不推断安装朝向或写为 PASS。
3. 用户实际拔掉雷达 USB、保持断开约 153.75 秒，再插回同一设备；STM32 by-id 始终存在。
   设备消失后诊断约 0.05 秒内被观测为不健康。允许 1 秒回调排空后直到插回没有任何 /scan。
   监督器自动回收旧 PID 5084：退出码 0、forced_stops=0，实际 /proc 已不存在。
   by-id 返回后原监督器 PID 5067 启动新 PID 5621，代次 1→2，没有重启 launch。
   首个新扫描约 3.202 秒恢复，健康诊断约 3.297 秒恢复；恢复后捕获 1212 帧。
   新源时间戳严格晚于拔线前的最后一帧，未观察到旧扫描补发。
   两次驱动查询的雷达 S/N 相同，USB 设备路径不变。
4. 向核对过命令行的非交互 launch PID 5056 发送 SIGINT；
   监督器与驱动正常退出，无 SIGTERM/SIGKILL 升级，驱动打印 Stop motor。
   /proc 中 5056、5067、5084、5621 均不存在，fuser 未发现雷达串口持有者。
   最终域内 /scan、原始扫描、/cmd_vel、/tf、/tf_static 发布者均为空，雷达测试已停止。

第一段实际记录 704.226 秒，含等待人工操作时间，并非全程固定目标标定。
扫描约 10.0080 Hz，时间戳严格递增，最大间隔约 0.10395 秒，新鲜度最大约 0.11183 秒。
共转发 7047 帧，7047 对全字段一致、无缺失的转发源摘要或字段差异。
拔插记录中 2147 对转发／原始字段全部一致；原始订阅各多 1 帧，
没有把未转发的源帧写为字段不一致或保证每个原始消息一定转发。
拔插结论及时间边界保存于 `usb_analysis.json`。

## 结论及下一步

软件迁移、扫描及距离一致性、单次 USB 自动恢复和退出释放检查完成。
本轮没有修改官方驱动或监督器生产代码，只增加只读观测工具及 Jetson 文档。
rosdep 初始化配置仍未处理，但构建依赖实际可用；它不影响已完成的本机构建与实物检查。
现阶段只保留实物角度方向待测，不重复本轮已通过项目。
后续确认牢固装车、实测位置与朝向时补做方向检查，再配置唯一 base_link→laser 安装 TF。
在此之前不接入建图或导航，也不发布猜测的安装 TF。

安装位置和朝向未测量，保持无安装 TF。没有借用 sim_lidar_link 作真实外参。
以上 PASS 范围仅针对已执行的项目，不代表整车／导航或未完成方向检查通过。

## 日志索引

后续安装信息（2026-10-13）见 [JETSON_MOUNTING_2026-10-13.md](JETSON_MOUNTING_2026-10-13.md)。
该补充不改变本次实物角度方向尚未验收的结论。

工作区 `logs/lidar/migration_2026-10-12/`：
`build.log`、`test.log`、`rosdep_check.log`、`device.json`、`udev_before.txt`、
`launch.log`、`baseline_summary.json`、`scans.jsonl`、`scans.progress.json`、
`scans.json`、`observer.log`、`distance_check.json`、`target_initial_snapshot.json`、
`usb_cycle.jsonl`、`usb_cycle.json`、`usb_analysis.json`、`usb_observer.log`、
`unplug_checkpoint.json`、`recovery_checkpoint.json`、`shutdown_request.json`、
`shutdown_process_check.json`。
