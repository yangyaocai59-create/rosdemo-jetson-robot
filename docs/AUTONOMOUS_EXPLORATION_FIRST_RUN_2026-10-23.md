# 首次有界自动探索建图记录

日期：2026-10-23。Jetson Orin Nano Super / Ubuntu 22.04 / ROS 2 Humble。

## 结论

**自动探索接入和首次60秒实车流程通过。** 用户确认行驶、转向正常，无碰撞，结束后已经停车。
本轮PC RViz未开，**尚未验收视觉地图/激光对齐、全场覆盖、尺寸精度或本轮保存地图重载定位**。
这是一张首次探索结果，不能写成完整地图覆盖验收或无人看护能力验收。

用户明确选择以现有IMU作为工程角度参考，优先推进自动探索。轮式/IMU约7.44%差异保留为精度项，不再作为本阶段阻塞条件；没有改轮距、轮径、IMU倍率或固件。

## 软件和固定速度

- 新源码仓库：<https://github.com/robo-friends/m-explore-ros2>，提交 `326cf8a0b487c34246bb8f3326afbcd69576dc60`。
- 仅取 `explore`、`explore_lite_msgs`，在Jetson ARM64本机编译，不引入多机器人地图合并。
- 新本地包 `rosdemo_exploration`：复用唯一底盘/EKF/模型、C1雷达、SLAM Toolbox及Nav2。
- 上游只加ROS集成补丁：支持 `autostart=false`，暂停时禁止规划回调重新发目标。工程师固件仍为用户声明的0.19.1，未修改/烧录。
- 固定自动探索命令上限：**直线0.15 m/s、转向0.40 rad/s**。巡航与转向设置均已通过运行时参数服务核对。
- 保留底盘校准门控、命令200ms/STATUS300ms保护、碰撞监控及扫描断流门控；无自动清故障/重校准，无开机自启。
- 独立探索参数文件不改变原来的人工Nav2配置。运行速度会因路径、障碍和目标距离降低，不强制保持上限。

Jetson本机编译四包：`explore_lite_msgs`、`explore_lite`、`rosdemo_navigation`、`rosdemo_exploration`，全部成功。
隔离ROS域87/localhost的伪传感器及Nav2测试通过：启动不发目标、开始/取消、迟到回调不重启、运行时限、扫描过期暂停。
上游 `test_explore`：1项、0失败。完整版本、补丁和测试日志见证据目录。

## 真实静止预览

首先使用 `enable_motion=false` 启动新SLAM，不加载旧地图。
只有 `/navigation/cmd_vel_preview` 输出，真实 `/cmd_vel` 无发布者。
探索选出了目标，隔离预览产生最高0.15 m/s命令，四轮速度和轮式位移始终为零；暂停后输出归零。
随后正常停止整套预览，确认旧底盘/地图/导航进程退出，再启动唯一真实模式。

首个观察脚本因Humble诊断消息level为bytes而无法JSON序列化；修正观察脚本后重做预览通过。该问题没有修改底盘控制，也未驱动车辆。

## 首次60秒自动探索

用户确认场地平整无落差、有人现场看护、线缆不缠轮、遥控退出且能急停后执行：

```bash
ros2 launch rosdemo_exploration bringup.launch.py enable_motion:=true max_run_s:=60.0
ros2 service call /exploration/set_enabled std_srvs/srv/SetBool '{data: true}'
```

实际启动和服务命令保存在 `session.json`、`trial.jsonl`。所有目标由探索节点产生，没有PC键盘或人工导航目标混入。

| 检查项 | 实际结果 |
|---|---|
| 开始至自动时限暂停 | 60.0716秒（launch日志时间） |
| 实际最终命令话题 | `/cmd_vel`，唯一发布者scan_cmd_vel_guard |
| 命令最大vx / wz | 0.15 m/s / 0.40 rad/s |
| EKF估计路径长度 | 约3.8846 m，非卷尺真值 |
| 起终EKF位置 | 约(0,0) → (0.790,0.119) m；运动包含转向及返回附近，不代表闭环精度 |
| 地图 | 5cm分辨率；起始185×300，结束189×305栅格 |
| 已知栅格数 | 21594 → 43153（观察窗口端点，非覆盖率真值） |
| 轮式odom / 里程计 / 扫描 | 逐帧记录，发布者唯一 |
| STATUS超时 / 底盘ERROR | 0 / 0 |
| 时限后独立3秒停车检查 | 60个最终速度命令全零，四轮关节速度全零 |
| 用户现场反馈 | 行驶/转向正常、无碰撞、已经停车；RViz未开 |

命令上限不是对实车瞬时响应的硬限幅证明。EKF反馈瞬时峰值约0.1873 m/s、0.6341 rad/s，本轮没有额外校准或控制精度验收；保留原始数据，不把命令上限写成实测速度峰值。

## 已知未完成项

有11次规划失败/导航目标失败日志。部分边界质心在当前地图/代价地图下无可达路径，探索随后换目标；本轮确有行驶和地图扩展，不是原地生成空地图。
当前仍禁止规划穿越未知区域，保留碰撞/停止逻辑。没有为消除失败日志放开安全门控或修改固件。
后续可结合RViz检查可达边界及地图质量，决定是否需要改进边界落点；本轮不追加第二次实车动作，也不因此推回IMU整套验收。

原始ROS bag完整性检查为ok。map→odom有重复的变换时间戳记录，因此该计数没有被当作新的独立位姿样本；本轮未作PC视觉对齐验收。odom→base_footprint在观察窗口中时间戳持续递增。

## 地图与原始证据

保存前缀：`/home/jetson/rosdemo_maps/auto_explore_first_20261023_1904`。
已生成 `.yaml`、`.pgm`、`.posegraph`、`.data`；map_saver成功，SerializePoseGraph返回0。旧地图没有删除或覆盖。
保存成功与“重载定位通过”分别记录，后者本轮未做。

证据根目录：`/home/jetson/rosdemo_jetson_ws/logs/exploration/setup_20261023_184336`。

- `preview/`：隔离预览日志与成功复测记录。
- `real_60s/trial.jsonl`、`trial.json`：逐帧记录与摘要。
- `real_60s/first_run_analysis.json`：时限、命令、路径、地图及错误统计。
- `real_60s/runtime_parameters.json`：实际生效速度、门控、有效轮距和发布者。
- `real_60s/parked_snapshot.json`：用户反馈、独立停车检查和当前SLAM停车位姿估计。
- `real_60s/rosbag/`：命令、轮反馈、IMU、地图、扫描、TF、探索状态及诊断的CDR原始消息。
- `real_60s/map_save.log`、`posegraph_save.log`：保存结果。
- 根目录的源码归档、上游提交/补丁、软件版本与SHA256清单：用于复现本次配置。

当前真实模式已暂停，未继续发送探索目标；下一步先在PC查看本张地图，再决定继续探索。固定两端命令见 [探索包说明](../src/rosdemo_exploration/README.md)。

## 后续PC视觉确认

用户按本次PC RViz查看步骤回复“都正常”，记为本次实时地图、激光和TF显示正常。
首次自动探索基本流程及本次实时视觉检查完成；全场覆盖、尺寸精度、保存后重载定位仍未验收。
该反馈没有授权新增运动，车辆继续暂停。下一段建议180秒自动探索，仍按0.15m/s、0.40rad/s命令上限，到时暂停并保存；尚未执行。

反馈单独保存在证据目录pc_rviz_followup.json；先前归档和SHA256SUMS保留原始状态，未重写历史取证包。
