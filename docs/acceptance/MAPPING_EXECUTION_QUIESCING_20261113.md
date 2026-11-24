# 建图中途停车与最终退出的生命周期区分（2026-11-13）

范围：继续 W1/W2/W4 软件接入。未启动机器人、相机、底盘或雷达，未发送真实目标，未清故障、烧录、切换默认运动链或提交 Git。该批不等于完整建图执行器已装配。

## 发现的问题

建图状态机会周期保存，也会在探索结束后先停车保存，再启用返航。原候选执行协议仅有可续租的普通 HOLD/NAVIGATION 和不可继续的 FINALIZING：

- 过早报告 FINALIZING 会撤销控制权，随后无法正常返航。
- 在旧导航目标仍待取消/结果时报告 OBSERVING，会把未结束目标混入“已经空闲”的状态。
- 保留 NAVIGATING 则没有从执行状态上立即封锁旧的非零命令。

此外，原 Manager 在 NAVIGATION→HOLD 的第一帧先采集停车证据、再让路由器记录 HOLD 起始时间。证据时间自然早于新的起始时间，可能被正确的时序检查拒绝。

## 实现

### 1. QUIESCING：目标未结束期间只允许零速

`tools/framework/execution_health.py` 增加 QUIESCING，仅允许携带真实目标账本的健康协议 v2 使用。旧 v1 无账本不能声明该状态。

`tools/framework/phase_bound_source.py`：

1. 进入 QUIESCING 立即丢弃旧 NavigationIngress，清除可恢复导航的停车证明，并向原 Authority 提交零速。
2. 该状态中即使控制器仍输出非零，也只提交零速；旧 source 回调不能重新提交或撤销新阶段。
3. QUIESCING 不能声明自己已空闲，不能携带 quiescence 证明，也不能直接跳回 NAVIGATING/RETURNING。
4. 目标真正终态后先进入 HOLD，再由独立数据确认账本空闲、生产者零输出和四轮停止，之后才可进入下一段导航。
5. 执行器健康、输入新鲜度、时间、上下文、发布端等原检查保持。这里的“提交零速”不是实车四轮已停的证明。

`tools/tasks/managed_task_control.py` 改为：第一帧只进入 HOLD；后续仍处于 HOLD 时才采集本阶段停车证据。避免使用进入前的证明。

### 2. RoomMapper 状态与真实导航账本的投影

新增 `tools/framework/mapping_execution.py`，由 `rosdemo_auto_mapping` 安装包复制同一源码，并经原 installed-core 路径检查加载。

| 原 RoomMapper 状态 | 候选健康状态 | 条件 |
|---|---|---|
| 初次 PAUSED | INITIALIZING / READY_PAUSED | 未激活、空目标账本；就绪另需暂停监督器、新鲜输入、停车和地图观测 |
| STARTING / ARMING | ARMING | 空闲账本 |
| PLANNING / NAVIGATING | NAVIGATING 或 OBSERVING | 取决于实际目标是否提交/活跃，不能仅看本地 handle |
| RETURN_PLANNING / RETURNING / RETURN_VERIFY | RETURNING 或 OBSERVING | 同样按真实目标账本 |
| STOPPING，保存后继续或返航 | QUIESCING | 输入仍健康；保留未终态目标，命令只允许零速 |
| SAVING，保存后继续或返航 | OBSERVING | 目标必须已终态，不能用 cancel ACK 代替 |
| 最终停止、故障、DONE/PARTIAL 或已激活后的手动 PAUSED | FINALIZING | 不再续租；不要求失败输入重新恢复才撤销 |

`RoomMapper.execution_observation()` 从自身的 `NavigationTransport.control_observation()` 取账本，不从网页状态或清空的 goal_handle 猜测。初次就绪还核对监督器实际 paused、四轮停止和至少三次地图观测。它不启动定时心跳、不启用运动；正式执行器仍须从原 Manager 的继承通道取得激活 ACK。

### 3. 禁止误接旧整栈入口

`tools/tasks/mapping_adapter.py` 若收到 `ROSDEMO_EXECUTOR_HEALTH_FD`，立即拒绝旧 full bringup 路径，早于创建目录和子进程。候选托管建图必须使用后续的 task-only 执行器；不能为了通过 READY 检查再启动一份 SLAM/底盘。

## 验证范围

- `logs/acceptance/mapping_quiescing_20261113.xml`：47项通过，包含真实继承 socket、无害原 Manager 子进程及纯状态路由。
- `logs/acceptance/mapping_health_packaging_20261113.xml`：20项通过，包含安装核心路径、RoomMapper 实际字段投影和旧入口提前拒绝。
- 原 `mapping_navigation_ros_preview.py` 扩展：新安装包在隔离本机域中向专用假 Nav2 Action 发目标，核对 READY_PAUSED→QUIESCING→OBSERVING→FINALIZING；/cmd_vel 无发布者。没有实车、实际导航运动或停车证明。
- 统一软件检查：`logs/acceptance/foundation_mapping_quiescing_20261113/report.json` 已通过，complete/all_passed/source_unchanged 均为 true。框架694、运行管理230、任务315、其他组件627、建图128项；另有离线语音、故障矩阵、7包构建、安装核心逐文件比对及9项隔离ROS预览全部通过。报告 SHA-256：`ec2ada504fab244175641112c6af86eeab1bad40527f28199de5543ecbb9efef`。定向集合与统一集合重叠，不相加。
- 安装版建图 Action 预览确实记录了 READY_PAUSED→QUIESCING→OBSERVING→FINALIZING，实际 UUID 与假服务器收到的一致，取消 ACK 没有被当成终态，隔离执行器已清理。

同名 schema v2 新增阶段要求 Manager、executor、路由器一起部署；旧 v2 不认识它时应拒绝并停止，不能混装后降级成 NAVIGATING。当前未激活新发布。

## 仍需继续的软件工作

1. 正式 task-only 建图执行器：继承健康通道、同一 Runtime live-mapping 会话绑定、激活握手、周期心跳、取消、保存结果和原进程清理。
2. 同一 Runtime 内常驻设备/最终出口与每轮 SLAM/Nav2/RoomMapper 的拆分装配；新旧进程互斥和生产者账本仍须实接。
3. 正式 server/Manager 的 map_room guard、确认凭证、上下文及会话退役接通。`RuntimeManagedControl.prepare()` 仍拒绝尚未完整装配的 map_room；没有放开白名单。
4. 新统一安装发布、加载核对、激活和回退；完成全部软件装配与隔离验证后再安排实体移动验收。

W1—W6 仍未整体完成。不能因新增阶段和隔离回归通过，就宣称新版建图/返航闭环已经实车验收。
