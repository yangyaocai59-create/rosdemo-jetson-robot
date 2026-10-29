# 自动建图架构静止基线交付（2026-10-25）

这是本日首次静止基线记录；后续驶入、v2长段暂停及v3修正请以[AUTOMATIC_MAPPING_ACCEPTANCE_2026-10-25.md](AUTOMATIC_MAPPING_ACCEPTANCE_2026-10-25.md)为准。

这是早期基线当时状态的归档，表中“待执行”和末段“尚未发送”均指该基线时点。当天后续v4实车300秒、新图保存及同位置静止重载已分别通过，请以最新验收报告和CONTINUE_TOMORROW.md为准，勿使用此旧基线检查点恢复当前停车位置。

| 操作 | 实际结果与证据 |
|---|---|
| 新工具语法及帮助 | bash -n、Python编译、--help通过 |
| 本机状态查询 | `logs/sessions/ops_20261025_110908_121445/status.json`：暂停、四轮0、底盘无故障，唯一odom/scan/cmd_vel来源符合预期 |
| 暂停与保存 | `logs/sessions/save_20261025_111021_506826/saved_state.json`：SerializePoseGraph和SaveMap均result=0，四轮0、底盘IDLE |
| 新地图 | `~/rosdemo_maps/architecture_baseline_20261025`，yaml148B、pgm69679B、posegraph125572431B、data110982233B，旧图未覆盖 |
| 新检查点 | `~/rosdemo_checkpoints/robot_20261025_111032_564277`，停车估计(0.40845,0.06164,0.12048rad)，不是外部测量真值 |
| 检查点校验 | `bash tools/robot.sh check latest`返回all matched；包含地图、恢复参数、控制配置、代码与关键二进制哈希 |
| 今日静止定位 | 用户确认PC地图、激光、TF、位置和朝向正确；使用原来源图完成，不能等同于新基线重载通过 |
| 建图回放 | 172.808秒隔离回放通过；地图源龄峰值5.130秒、6秒门控超限0，无硬件/运动发布者 |
| 定位回放 | 172.829秒隔离回放通过；地图源龄峰值4.826秒、6秒门控超限0，无硬件/运动发布者 |
| 单次驶入、300秒实车、新检查点重载 | 待执行，待实车确认后另行记录 |

软件版本：Linux5.15.148-tegra/aarch64、robot_localization3.5.4、Nav2 1.1.20、SLAM2.6.10工作空间补丁v2；完整包版本及补丁元数据在`logs/sessions/architecture_delivery_20261025/software_and_scope.json`。固件版本0.19.1来自用户交接，本次未修改或烧录。

安全门控、雷达/地图源时间戳及有效轮距不改，不自动校准、不增加开机自启。默认前沿探索与有限区域任务互斥；有限区域任务只发送Nav2目标，通过独立心跳和时限监督，不能绕过唯一速度出口。当前实车暂停，今日尚未发送自主运动目标。

操作入口及数据流：[AUTOMATIC_MAPPING_ARCHITECTURE.md](AUTOMATIC_MAPPING_ARCHITECTURE.md)。摄像头：[CAMERA_INTEGRATION_CONTRACT.md](CAMERA_INTEGRATION_CONTRACT.md)。后续先完成既定单次驶入和300秒运行、保存与重载静止核对，再选具体相机驱动，避免反复扩大验收范围。
