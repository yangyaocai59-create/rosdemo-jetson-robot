# 实体 RPLIDAR C1 独立入口

仅包裹已安装的官方 `sllidar_ros2`，不修改官方源码，不启动底盘、TF、SLAM、
Nav2 或任务。默认 `enable_lidar=false`，启动文件不开硬件。

Jetson 已完成本机构建、71 项软件检查、静止扫描、80 cm 墙面距离一致性和一次 USB 自动恢复。
2026-10-13 已补齐实物前方／右侧方向检查，测试结束时驱动已停止且串口释放。
范围、命令与日志见 [Jetson 验收记录](JETSON_ACCEPTANCE_2026-10-12.md)。
暂定安装 TF 由 `rosdemo_description` 的既有模型发布器唯一发布，平移尺寸仍待实测修订，
见 [安装与方向记录](JETSON_MOUNTING_2026-10-13.md)。本包不另发安装 TF。
正式定位与雷达同域手动静止联调也已通过，完整命令与限制见
[联调验收](JETSON_INTEGRATED_ACCEPTANCE_2026-10-13.md)。

Jetson 手动独立启动（此 by-id 已在本机核对；换适配器后重新核对）：

```bash
source /opt/ros/humble/setup.bash
source ~/rosdemo_jetson_ws/install/setup.bash
export ROS_DOMAIN_ID=97 ROS_LOCALHOST_ONLY=1
ros2 launch rosdemo_lidar c1.launch.py enable_lidar:=true \
  serial_port:=/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0
```

请勿同时运行另一份官方驱动。串口必须显式提供一个 by-id 设备；不会枚举、
猜测或抢占其他串口。正常停止用 Ctrl+C。缺失设备时等待，不退出或忙循环。

`scripts/verify_usb_recovery.py` 保留电脑端历史配置（含 /home/yang 路径），
不作为 Jetson 可直接执行的验收入口。本机使用工作区 tools/lidar_observer.py
配合上面的唯一 launch 进行观测和人工拔插，没有同时启动该旧脚本。

## 数据与恢复

- `/scan`：通过新鲜度、严格递增源时间戳、frame/数组/字段和唯一原始发布者
  检查的真实扫描。SensorData QoS（best effort/volatile），原始时间戳和载荷
  不变；不缓存补发、不制造时间戳、不发布假扫描。
- `/diagnostics`：2 Hz 健康与恢复状态，含子进程 PID、代次、帧计数、源时间戳、
  最近有效接收间隔、退出码与强制清理次数。节点/话题存在不等于健康。
- 私有 `_c1_raw_scan`：官方驱动原始输出，仅供监督器检查；上层订阅 `/scan`。
  官方驱动命名空间为 `<namespace>/c1_driver`，服务只涉及雷达电机。

| 参数 | 默认值 | 含义 |
|---|---|---|
| serial_port | 空，需显式提供 | 唯一 `/dev/serial/by-id/…` 路径 |
| frame_id | laser | 雷达坐标系名字，不发布安装 TF |
| scan_topic | /scan | 已验证扫描输出，可改为隔离测试话题 |
| diagnostics_topic | /diagnostics | 健康输出，可改为隔离测试话题 |
| startup_timeout | 8.0 s | 启动后等有效新帧上限 |
| scan_timeout | 1.0 s | 运行中没有有效新扫描的超时 |
| retry_delay | 2.0 s | 旧驱动结束后的重试间隔 |
| max_source_age | 0.5 s | 可接受源帧最大年龄，允许未来误差 0.1 s |

参数启动后只读（`use_sim_time` 必须 false）。启动入口可设置 namespace 和
前四项参数；时间门限需要自定义时直接 `ros2 run … --ros-args -p …`。
串口 460800、Standard、inverted=false、角度补偿 true 保持已验证配置；
scan_frequency=10.0 沿用官方设置，实测频率才是接收频率依据。

设备消失或有效扫描超时 → 标记不健康 → 给本程序持有的旧 PID 发 SIGINT →
等待退出、释放句柄 → 冷却 → 等待同一 by-id 出现 → 重新启动 → 收到本次
启动之后的新鲜帧才恢复健康。单调时钟用于超时，ROS 系统时钟用于源帧年龄。
最多等待 SIGINT 4 秒、SIGTERM 1 秒、SIGKILL 1 秒；不能回收时退出并拒绝
重启，避免两份驱动并存。Linux 子进程有父进程死亡 SIGINT 保护，这是尽力
退出机制，不代替系统崩溃/卡死验收或硬件停转保证。

这不是车辆安全控制器：扫描停流期间上层必须拒绝依赖雷达的导航；不会恢复
任何速度命令或导航任务。拔线期间停止命令无法保证送达；安装外参、整车定位、
SLAM/导航、长期运行和 Jetson ARM 部署均需另行验收。

## 验证

```bash
cd /home/yang/Project/ros2_ws
colcon build --packages-select rosdemo_lidar
colcon test --packages-select rosdemo_lidar
colcon test-result --test-result-base build/rosdemo_lidar --verbose
```

物理拔插验收使用 localhost 隔离域 97，输出重映射至 `/lidar_test/scan` 和
`/lidar_test/diagnostics`，不接实车速度链路。需同时观察真实设备消失/返回、
新扫描停止/恢复、代次与 PID 更新、不健康→健康、源时间戳和串口退出释放。
离线测试通过不代表物理自动恢复通过。

当前电脑的物理验收脚本是 `scripts/verify_usb_recovery.py`，也安装到包的 share
目录；全程最多 180 秒，阶段输出提示何时拔/插 USB。脚本固定已核对的适配器
和雷达 SN、隔离域 97，不能不经核对用于其他设备。请仅在明确准备好后运行：

```bash
export ROS_DOMAIN_ID=97 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset CYCLONEDDS_URI
python3 src/rosdemo_lidar/scripts/verify_usb_recovery.py
```

订阅使用 Humble 的单消息回调；私有话题按唯一发布者的节点名/命名空间检查，
这是可信本机 ROS 图隔离，不是防恶意发布者的安全认证。

静止转发复核可加 `--static-only`：最多 30 秒，不要求拔插，至少 60 个新鲜
转发帧和 30 对同源时间戳的全字段相等样本。独立订阅可能未同时观测到每帧，
因此按源时间戳对照并分别记录“未观测到原帧”和“实际字段不一致”；任一
已配对字段不一致即失败，不把缺失观察冒充匹配。比较包含完整 header、全部
扫描元数据、ranges 与 intensities，不对原始 CDR 重序列化字节作绝对一致性承诺。
该模式只验证静止转发，不替代物理 USB 拔插验收；历史 FAIL 报告保留。


## 0.1.1：关停时防止重复SIGINT打断清理

进入finally后忽略后续SIGINT，继续关闭并回收已拥有的官方雷达子进程。
扫描数据、串口、QoS、恢复策略和时限均不变。编译及一次实际入口重复中断专项通过，
专项使用不存在的设备路径、未访问真实USB；整栈组合在下一次正常任务收尾确认。
见工作空间docs/ROOM_SHUTDOWN_REVIEW_2026-10-26.md。
