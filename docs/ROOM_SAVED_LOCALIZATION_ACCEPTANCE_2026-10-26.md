# 房间地图独立重载：原位静止验收与运行优化

2026-10-26，模块0.2.2。用户确认上轮返航后车体位置/朝向未变、设备正常、遥控退出。本轮仅独立加载已保存地图，未行驶、未重建新图、未启动Nav2，未校准IMU、清除故障或修改/烧录固件。

## 验收结果

**本轮原位独立重载、60秒静止定位通过。** 用户确认PC地图/激光/TF对齐，模型位置和朝向正确。上一轮9×6m建图与自动返航结果保留；搬动后重定位、重载后运动和动态行人场景不由本次静止检查替代。

- 来源地图：`~/rosdemo_room_sessions/box_9x6_20261026_clearance_retry/map_002`，校验yaml/pgm/posegraph/data后加载。
- 新独立定位记录：`~/rosdemo_room_sessions/localization_runs/reload_20261026_acceptance/`。
- 已完全结束上轮建图进程，本轮启动`localization_slam_toolbox_node`从磁盘读图，使用保存停车估计约(-0.074434,-0.011012,-0.018924rad)作初值，不声称自动全局找回未知位置。

| 检查 | 实际结果 |
|---|---|
| 采样 | 60.004秒，/odom 3000条、/scan 600条、四轮1200条、/map 60条 |
| 原位稳定 | 最大相对位置偏移0.005828m；航向极差0.090824°，为定位估计而非外部精度标定 |
| 来源频率 | /odom约50.00Hz，/scan约9.99Hz，四轮约20.00Hz，地图约1.00Hz |
| 轮速 | 全部0；没有/cmd_vel或隔离速度话题发布者 |
| 输出隔离 | 底盘仅订阅/relocalization/cmd_vel_disabled，未启动导航、控制器、探索器 |
| 所有权 | 单一EKF发布/odom，单一雷达和SLAM发布；现有参数验证driver publish_tf=false、EKF publish_tf=true、校准门控保留 |
| TF | map→odom、odom→base_footprint均存在；各对应一个声明节点，未取得逐消息GID归属证明 |
| 地图/扫描辅助对齐统计 | 191570个有效图内端点，距保存图占用格中位0m、95分位0.05m、99.91%不超过0.15m；这是场景匹配辅助统计，不是全局精度认证 |
| 输入/诊断 | 60秒采样无时效/TF异常，最后USB/雷达/协议等诊断正常 |
| PC反馈 | 用户确认地图、激光、TF对齐，位置和朝向正确 |

`static_result.json`和`static_samples.jsonl`为统计及原始位姿；`runtime_ownership.json`为参数/话题所有权核对；`session.json`、`localization.yaml`、runtime.log、onsite_feedback.json和录制bag保留。源码检查按Humble实际rclpy接口使用单参数订阅回调，未把测试脚本接口错误写成实车故障。

## 已实现的使用优化

增加独立命令`room_mapping.sh localize --same-pose`：默认读取本模块最新保存地图，先校验四文件hash；需要明确same-pose或地图实际initial-pose，保存初值过期会拒绝。只启动已有定位/底盘/EKF/雷达，底盘速度订阅隔离，不启动Nav2或探索目标。运行目录与建图目录分离，不覆盖建图latest_session或地图文件；原始家位置保留。

修正两层launch退出回调：已在正常Shutdown中的进程退出不再重复发Shutdown；意外退出（包括退出码0但任务尚未结束）仍触发整栈停止。45项单元/配置/CLI检查通过；隔离域93真实ROS节点验证正常退出新增Shutdown次数0、意外退出次数1，两次launch均返回0，未出现ROS adapter重复关闭错误。对应源码仅改变退出事件处理，不放宽传感器/底盘/运动门控。

上次Nav2启动超时来自生命周期服务configure响应丢失。本轮只定位不需要Nav2，因此不触发该服务链；这不能声称已根治Nav2偶发启动超时。探索仍保留60秒输入就绪上限，超时停止并明确日志原因，不自动清锁或盲目重启运动。下一步有必要做冷启动稳定性回归。

## 可独立使用的命令

仅查看已保存地图和原位定位，Jetson终端（停机后未移动车体才可same-pose）：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize --same-pose
```

可显式指定保存元数据，避免加载错图：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize \
  --saved ~/rosdemo_room_sessions/box_9x6_20261026_clearance_retry/latest_saved.json \
  --same-pose
```

车体搬动后用`--initial-pose x y yaw`（ROS地图坐标、米/弧度）替代same-pose，再在PC确认或设置2D Pose Estimate；仍只定位，不行驶。此命令不是自动在任意陌生位置找回地图。Ctrl+C正常退出定位终端以收尾录制。

PC桌面本地终端（不是Jetson/SSH），继续用现有配置：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

新房间从零探索仍用run；只定位用localize；续建需launch/run显式resume。三个用途分开，localize模式没有start/pause/return-home任务服务。后续相机/识别继续独立，不混入本模块。

## 后续真正值得验收的项目

优先做临时行人挡路后停车/等待/重规划恢复，再做另一间陌生房间及窄通道/不可达区域结束判定。当前45cm障碍留距和50cm全局规划半径较保守，可能限制窄通道，需结合真实停车区和外部通道尺寸核对；不得为通过测试直接缩小停车保护。之后才考虑搬动后重定位、重载后的运动及多次冷启动稳定性。无需重复整套IMU/固件测试。

最终收尾：真实静止定位会话正常SIGINT退出码0，没有重复ROS adapter关闭错误；全部机器人进程退出，bag已收尾并通过只读SQLite quick_check。四个来源地图文件hash不变。保留latest_saved.before_reload_acceptance.json，latest_saved和房间指针更新独立静止重载通过及证据路径，未改写原始建图result快照。
