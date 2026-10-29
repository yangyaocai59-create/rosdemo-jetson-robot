# Jetson 本机地图／激光对齐排查与静止修正

日期：2026-10-15，Asia/Shanghai。系统 SLAM Toolbox 2.6.10。

用户报告 PC RViz 地图与激光点偏离，要求先在 Jetson 本机检查。
本次未运行 Jetson RViz；直接采集 Jetson `/map`、`/scan`、TF、IMU、里程计和轮反馈，
按扫描源时间戳变换点坐标，离线生成叠加图。用户明确确认车体全程静止、未触碰。

## 结论与实际修改

偏差存在于 Jetson 本机数据，不是 PC 独有的渲染问题。
IMU 在静止时仍有残余角速度；原参数 `minimum_travel_distance=0.1` 又使
当前异步 SLAM 在没有平移时不再进行扫描匹配，地图与实时点云因航向漂移持续错位。

核对官方 **2.6.10** 实现：`shouldProcessScan()` 在时间筛选之后，
仍以 `last_pose.SquaredDistance(pose) < 0.8 * minimum_travel_distance^2`
拒绝扫描；Pose2::SquaredDistance 仅比较平移位置。因此原配置需要约 0.0894 m 平移，
`minimum_travel_heading` 不能绕过这一前置检查。
[对应版本源码](https://github.com/SteveMacenski/slam_toolbox/blob/2.6.10/src/slam_toolbox_common.cpp#L462)。

只修改 `config/mapper.yaml`：

```yaml
minimum_travel_distance: 0.0
minimum_time_interval: 0.5
```

按时间限制匹配最多约 2 Hz，使静止时也能用雷达修正 map -> odom。
Jetson 本机重新编译 rosdemo_mapping 通过，并在另存当前图后单独重启 SLAM。
运行参数实际查询为 double 0.0 / 0.5，见 `runtime_parameters.log` 和完整参数快照。
未修改 IMU 数据、融合输入、安装 TF、底盘门控；未重校准、烧录或发布运动指令。

## 前后证据

数据目录：`logs/mapping/alignment_review_2026-10-15/`；修正后采样位于 `after/`。

| 项目 | 修改前 | 修改后 |
| --- | --- | --- |
| 有效 TF 样本时间跨度 | 27.38 s | 59.65 s |
| 轮速／里程计平移 | 全零／0 m | 全零／0 m |
| odom 下车体航向变化 | +5.38° | +11.16° |
| map -> odom 航向变化 | 0° | -11.00° |
| map 下车体航向变化 | +5.38° | +0.166° |
| map 下车体航向峰峰值 | 持续漂移 | 约 0.46° |
| 静止扫描匹配 | 地图 15 帧内容哈希完全相同 | /pose 109 条，约 1.81 Hz |
| 最后一帧点到占用栅格中心距离中位数 | 0.409 m | 0.0232 m |
| 同一距离 P90 | 1.328 m | 0.0400 m |

距离指标使用 0.10–5.0 m 有效回波与地图中占用值 >=50 的格中心，
不是卷尺距离精度或整张地图的几何精度验收。地图分辨率 0.05 m。
修正后最新一帧的选定点全部在占用格中心 0.10 m 内。

修正后雷达约 9.99 Hz、接收时源时间戳年龄中位数约 0.103 s。
即时查询曾在 40 s 处出现一条约 1.26 ms 的未来外推，说明观察器当时先处理了
扫描回调、相应 TF 尚未入缓存。针对这个现象只补做一次延迟 0.10 s 的查询：
**89/89** 帧仍用原扫描时间戳查询 `map <- laser` 成功，没有给扫描改时间戳。
首次观察器启动的 TF 缓存预热失败也完整保留，不将其当成持续运行故障。

完整 TF 安装值仍为：base_footprint -> base_link z=0.0325 m，
base_link -> imu_link=(0,0,0.140) m，imu_link -> laser=(0.090,0,0.055) m、yaw=π。
`/map`、`/scan`、`/odom` 分别由 SLAM、雷达监督器、EKF 唯一发布；无速度发布者。
整个静止对比末尾底盘 IDLE、无故障、flags=0x0150、请求速度零。

原始与分析文件：`capture.json/.npz`、`analysis.json`、`comparison.json`；
修正后叠加图为 `after/map_scan_actual.png`，它直接使用真实 TF，没有做离线拟合补偿。
另有离线旋转拟合图仅用于诊断，该拟合角从未写入 TF 或 ROS 数据路径。

## 保留与后续

旧参数在 `mapper_before.yaml`，修改前地图四文件在同目录 `before_fix.*`。
此前首图和新一轮备份均未覆盖。当前 SLAM launch PID 10826、子进程 10827；
底盘／EKF／雷达继续原进程。最新索引为 `logs/mapping/current_processes.json`。

IMU 静止角速度均值仍约 **0.00327 rad/s（0.187°/s）**，原始里程计仍会偏航；
本次证明雷达能够在静止时持续提供地图航向校正，不能把它写成 IMU 零偏已解决。
长期图优化规模也需后续观察：按时间处理会在静止时继续添加扫描节点。
当前只完成静止对齐检查，尚未验收运动对齐、闭环、导航或自动探索。

PC 不需要重新复制配置，可继续运行 `bash ~/rosdemo_rviz/start_rviz.sh`。
先静止确认地图／激光视觉对齐，再安排小范围低速建图，Nav2 保持未启动。
