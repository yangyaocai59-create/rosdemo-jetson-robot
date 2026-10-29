# 后续硬件与迁移顺序

2026-10-23 当前决定：用户要求优先推进自动探索，工程上暂用现有IMU角度参考，
不再以轮式/IMU比例精度项阻塞。自动探索命令上限固定为直线0.15 m/s、转向0.40 rad/s；
接近障碍/目标仍自动减速，底盘安全门控保留。已完成首次有界60秒自动探索，
用户确认无碰撞且正常停车，地图已保存；全场覆盖和本张地图重载定位尚未验收。
详见 [首次自动探索记录](AUTONOMOUS_EXPLORATION_FIRST_RUN_2026-10-23.md)。以下按日期保留历史。

2026-10-12 用户确认：计划使用 SLAMTEC RPLIDAR，型号 **C1M1-R2**，USB 连接。
当前底盘为 STM32 USB CDC，设备标识为
`usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00`。

顺序：整机重启和车辆断电恢复 → 持续运行与地面标定 → 雷达接入 → 手动 SLAM。
每阶段分别记录验收；开机自启和导航另行安排。

2026-10-14 当前 IMU 已改为 SPI MPU6500，STM32 固件为 0.14.2。
只读解码、保存零偏恢复门控、架空启停和完全断电恢复检查完成；
普通重启不因 `bias=1、cal_result=0` 重校准，静止偏航残差仍保留。
见 [MPU6500 接入记录](../src/rosdemo_localization/docs/JETSON_MPU6500_ACCEPTANCE_2026-10-14.md)。
下一步建议先做地面实际转向与静止残差记录，再安排雷达随车运动检查；
本阶段暂不进入 SLAM / Nav2，固件仍由下位机工程师负责。

同日后续：按用户要求缩小回归范围，完成简短地面转向与 PC RViz 观察，
IMU／EKF 方向和运动中扫描 TF 通过，未追加较长静止或重启测试。
见 [地面转向记录](../src/rosdemo_lidar/JETSON_GROUND_TURN_2026-10-14.md)。
下一阶段可准备手动建图；静止残差继续作为定位精度优化项跟踪。

整机重启和车辆完全断电恢复已完成一轮检查，结果见
[重启与断电恢复记录](../src/rosdemo_localization/docs/JETSON_REBOOT_ACCEPTANCE_2026-10-12.md)。
2026-10-13 更新：持续观察、地面测距和雷达独立接入已推进并分别归档。
雷达本机编译、扫描、距离一致性、一次 USB 恢复、暂定安装 TF 和实物方向检查完成。
见 [雷达验收](../src/rosdemo_lidar/JETSON_ACCEPTANCE_2026-10-12.md) 与
[安装／方向记录](../src/rosdemo_lidar/JETSON_MOUNTING_2026-10-13.md)。
正式定位和雷达手动静止联调已完成，同域 TF 连通性与发布者唯一性检查通过，
见 [联调验收](../src/rosdemo_lidar/JETSON_INTEGRATED_ACCEPTANCE_2026-10-13.md)。
PC 端 RViz 静止观察已由用户确认模型、激光、TF 均正常，Jetson 不承担可视化，
见 [PC RViz 记录](PC_RVIZ_2026-10-13.md)。下一阶段为用户低速操作下的扫描／TF 检查。
尚未接入 SLAM、导航或自启；外参平移仍按用户指定暂定，待实测替换。

## 原雷达准备计划（2026-10-12，保留历史）

查阅官方 ROS 2 驱动仓库：
[Slamtec/sllidar_ros2](https://github.com/Slamtec/sllidar_ros2)。
[C1 启动文件](https://github.com/Slamtec/sllidar_ros2/blob/main/launch/sllidar_c1_launch.py)
的默认参数是串口、460800 baud、Standard 扫描模式、frame_id=laser。
这些是驱动默认值，实际迁移时需要核对所用版本和实物。

- 后续从官方源码在 Jetson 本机编译，并记录所用提交版本。
- 雷达连接后读取 `/dev/serial/by-id/`，为雷达和底盘各自选择已核实的设备路径。
  不直接套用驱动默认 `/dev/ttyUSB0`，也不通过开放所有用户串口权限解决问题。
- 初次检查 `/scan` 的频率、时间戳、有效点、距离和扫描方向。
- 按实际安装位置与方向设置雷达到车体的静态 TF，不沿用仿真传感器占位尺寸。
- 基础雷达数据检查通过后，再启动手动 SLAM。

上述为最初准备阶段记录，执行结果以开头链接的验收记录为准。
