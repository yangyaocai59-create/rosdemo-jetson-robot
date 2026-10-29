# Jetson 雷达暂定安装 TF

日期：2026-10-13，Asia/Shanghai。
状态：暂定外参已配置，本机编译、独立域静态 TF 和实物前方／右侧方向检查通过；平移外参仍为暂定值。

## 参数及来源

用户确认雷达中心在 IMU 前方 4 cm、USB 接口朝车尾、雷达正放。
“同一平面”指两个设备的安装底面等高，并非两个感测中心等高。
用户提供外壳尺寸 55.6 × 55.6 × 41.3 mm，但未据此推算扫描原点。
随后用户指定“现在就暂定为与 imu 平面高 35 mm 就可以”，
本次按扫描原点相对 `imu_link` 上移 35 mm 实现，作为可调整的暂定值。

| 参数 | 当前值 | 依据 |
| --- | --- | --- |
| 父坐标系 | `imu_link` | 使用用户提供的相对 IMU 尺寸 |
| 子坐标系 | `laser` | 与现有 `/scan.header.frame_id` 一致 |
| x | +0.040 m | 用户提供：前方 4 cm |
| y | 0 m | 暂定左右无偏移 |
| z | +0.035 m | 用户指定的暂定高度差 |
| roll / pitch | 0 / 0 rad | 正放、暂按扫描面水平 |
| yaw | pi rad（180°） | USB 朝车尾，实物前方／右侧对应关系已确认；未做精确角度标定 |

2026-10-12 的墙面测距中，USB 对面的目标位于扫描 ±180° 附近。
结合 USB 朝车尾，可推断扫描 +X 朝车尾，因此安装 yaw 暂取 pi。
官方驱动 `sllidar_node.cpp` 的 `publish_scan()` 对角度和距离数组有对应变换；
保留既有 `inverted=false`，通过安装 TF 表达朝向。
随后实物方向检查支持这一安装朝向，详见下文。

## 实现与 TF 所有权

修改 `rosdemo_description/urdf/rosdemo.urdf.xacro`：

```text
base_footprint → base_link → imu_link → laser
                                 xyz = 0.040 0 0.035
                                 rpy = 0 0 pi
```

`lidar_joint` 为固定关节，由原有 `robot_state_publisher` 唯一发布。
不另起 `static_transform_publisher`，`rosdemo_lidar c1.launch.py` 仍只管理雷达驱动。
现有底盘／定位启动文件使用该模型，下一次启动会自动包含此固定关节，
不需要重复启动底盘或额外启动一份模型发布器。

xacro 参数：`lidar_enabled` 默认 true，`lidar_xyz` 默认 `0.040 0 0.035`，
`lidar_rpy` 默认 `0 0 3.141592653589793`。这些参数目前仅由 xacro 接受，
没有作为底盘／display launch 参数公开。
`simulation:=true` 时不输出真实 `laser`，保留原来的 `sim_lidar_link`。
没有根据外壳尺寸添加缺少原点依据的外观或碰撞模型。

现有 `base_link → imu_link` 仍为 `(0, 0, 0.100)` m、无旋转，注释明确是占位。
因此当前模型推导的 `base_link → laser` 为 `(0.040, 0, 0.135)` m，
相对 `base_footprint` 的高度为 0.1675 m（加模型轮半径 0.0325 m）。
这些是模型计算值，不能当作实测离地高度；本轮没有重新标定 IMU 安装位置。

## 本机执行与结果

工作目录 `~/rosdemo_jetson_ws`。在清理旧 overlay 环境后加载本机 ROS：

```bash
source /opt/ros/humble/setup.bash
colcon build --packages-select rosdemo_description --symlink-install
source install/setup.bash
ROS_DOMAIN_ID=97 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp \
  python3 logs/lidar/mounting_2026-10-13/verify_mount.py
```

结果：

- 本机编译成功，1 个包，总计约 1.40 秒。
- 安装目录模型展开成功，真实 `laser` 只有一个父关节。
- 仿真模式和显式禁用模式不包含真实 `laser`；修改 xacro 外参的覆盖检查通过。
- 域 97 启动一个 `robot_state_publisher`，实际收到 `imu_link → laser`：
  平移 `[0.04, 0, 0.035]` m，四元数约 `[0, 0, 1, 0]`。
- `/tf_static` 唯一发布者为 `robot_state_publisher`。
- 测试域内 `/odom`、`/cmd_vel`、`/scan` 没有发布者；仅验证模型，没有启动硬件驱动。
- 验证结束后 SIGINT 正常退出，退出码 0，没有留下模型发布进程。

日志：`logs/lidar/mounting_2026-10-13/` 中的 `build.log`、
`verify_mount.py`、`result.json`、`robot_state_publisher.log` 和各模式展开后的 URDF。
PASS 仅指模型与静态 TF 的软件检查，不代表外参已实测标定或实物方向检查通过。

## 实物方向检查

2026-10-13 在独立域 97 手动启动唯一的 `rosdemo_lidar c1.launch.py` 和一个
`robot_state_publisher`，没有启动底盘驱动。两次各采集约 15 秒：

| 目标实际位置 | 扫描帧数 | 频率 | 目标点在 base_link 的中位位置（m） |
| --- | --- | --- | --- |
| 车头正前方 | 151 | 10.0063 Hz | x=+0.4848，y=+0.0175 |
| 车辆右侧 | 150 | 10.0032 Hz | x=+0.0970，y=−0.5302 |

第二阶段最初使用 `left` 文件名，是按尚未澄清的口头方位命名。
用户随后明确：站在车头面对小车，将目标放在自己的左手边；这实际是车辆右侧。
保留原始文件名和数据，并将这一更正写入 `physical_direction_result.json`。
不把第二阶段误记为车辆左侧，也不因视角误会翻转扫描数据或修改驱动参数。

使用两个阶段最后 50 帧的逐角度距离中位数比较，要求距离变化超过 0.15 m：
原前方目标移开对应 46 个点，右侧新增目标对应 38 个点。
前方落在 +X、右侧落在 −Y，实物平面方向检查通过；不是精确 yaw 或距离标定。
个别角度没有返回，统计脚本打印 All-NaN slice 提示并跳过无效点；没有改变原始扫描。

实际 TF 为 `base_link → laser`：平移 `[0.040, 0, 0.135]` m、yaw=pi。
`/scan` 唯一发布者 `/c1_supervisor`，私有原始扫描唯一发布者 `/c1_driver/c1`，
`/tf_static` 唯一发布者 `/robot_state_publisher`；无 `/cmd_vel` 或 `/odom` 发布者。
诊断 healthy=True，rejected_scans=0，forced_stops=0。
采集结束后向已核对命令行的测试进程发送 SIGINT，驱动打印 Stop motor 并正常退出；
串口释放，域 97 的上述扫描及 TF 话题无发布者。

执行命令（已加载本机 ROS/workspace，ROS_DOMAIN_ID=97、ROS_LOCALHOST_ONLY=1）：

```bash
ros2 run robot_state_publisher robot_state_publisher --ros-args \
  --params-file logs/lidar/mounting_2026-10-13/rsp_params.yaml
ros2 launch --noninteractive rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
python3 logs/lidar/direction_2026-10-13_170112/capture_direction.py front
# 用户移动目标并确认摆放后，单独执行下一条；left 是当时的阶段标签。
python3 logs/lidar/direction_2026-10-13_170112/capture_direction.py left
```

两个启动命令在独立进程中并行运行；上面的模型启动仅用于无底盘的独立检查，
之后若使用正式底盘启动，不要再额外启动这份模型发布器。
原始日志目录：`logs/lidar/direction_2026-10-13_170112/`，含两阶段扫描、
诊断、实际 TF、图信息、启动日志、`physical_direction_result.json` 和退出检查。

## 下一步

雷达独立接入阶段完成。同日随后完成正式定位与雷达手动静止联调，
见 [联调验收](JETSON_INTEGRATED_ACCEPTANCE_2026-10-13.md)。
移动中的扫描／TF 仍待验证；实际测量到安装尺寸后再替换暂定外参。

保留既有频率、距离、USB 拔插恢复和固件交付结果，不重复这些已完成项目。
本阶段继续手动运行，不接入 SLAM、导航或开机自启。
