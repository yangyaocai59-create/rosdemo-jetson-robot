# 建图配置准备与启动解耦（2026-11-12）

本批是 W1/W2/W4 剩余接入工作的一个软件检查点，不是新版整栈交付或发车许可。没有启动实体设备、发送速度、修改固件、清故障、提交 Git 或改写冻结安装。

## 发现和修改

旧 CLI 在完成恢复地图、返航参数等检查前就创建会话目录，并把配置生成、写入、环境修改和整栈启动集中在一个函数中。这样不能直接复用 Runtime 已准备的 SLAM；失败还可能留下没有完成配置的目录。

新增 `src/rosdemo_auto_mapping/rosdemo_auto_mapping/session_plan.py`：

- `SessionOptions` 明确任务输入；`build_session_plan()` 只返回配置字节。恢复已有地图时读取并验证指定文件，其他情况下不读历史地图。它不写盘、不运行进程、不修改 ROS 环境。
- 深拷贝房间、SLAM、Nav2 输入；范围、返航策略、限速、碰撞停止多边形和恢复语义沿用原实现。库调用也拒绝布尔数字、非有限数、缺失矩形边和不支持的模式。
- `publish_session_plan()` 只创建全新目录，以独占文件写入、逐文件刷新和目录刷新保存；配置完成后最后写入 `session.json`。失败保留诊断现场，不覆盖或复用半成品目录，不修改最新会话指针。
- 新会话记录四个输入文件的 SHA-256。`load_session_plan()` 限制读取大小、拒绝符号链接/非普通文件、核对目录与摘要，返回同次读取的快照。
- CLI 已使用上述准备/写盘接口；`room.launch.py` 在创建启动动作前核对，`RoomMapper` 在使用参数前再次核对。缺失会话元数据不再默认为合法暂停会话。
- 旧的完整会话可经 `allow_legacy=True` 显式读取，仍标识为无摘要旧格式；缺少摘要的一半字段不会自动降级。历史合成集成测试补齐显式暂停元数据，没有因此运行旧测试脚本。

摘要用于发现意外修改，不是防篡改签名或运动授权。拥有目录写权限的人仍可重写配置和摘要；原有授权、安全门控及正式部署验证继续独立负责。Nav2/SLAM 后续按路径读取配置，因此这里也不声称消除了恶意并发改写竞态。

## 实际参数差异

发现固定安装组件读取的基础 SLAM 配置为 `minimum_travel_distance=0.05`，而房间会话生成器要求 `0.0`。这会让候选组件与任务记录的静止建图行为不同。

`InstalledMappingComponent` 现在通过固定、不可由 HTTP/CLI 任意传入的 ROS 参数覆盖声明房间默认配置：

| 参数 | 实际值 |
|---|---:|
| resolution | 0.05 |
| minimum_time_interval | 1.0 |
| minimum_travel_distance | 0.0 |
| occupancy_temporal_clearing | false |

安装配置本身不变，进程仍只运行安装版 async SLAM，四个原生更改入口仍私有。组件回执新增实际参数摘要和固定覆盖列表。

`verify_session_parameters()` 对会话 mapper.yaml 的完整参数对象与实际启动参数做一致性比较；范围不影响 SLAM 参数，但请求另一静止采样频率、分辨率、旧地图或不同 TF 等会明确拒绝。该方法只证明配置兼容，不证明进程就绪、定位对齐或允许运动；正式 Manager 接入时必须调用它，不能只展示摘要。

## 验证

- `logs/acceptance/mapping_session_plan_20261112.xml`：43 项通过，含原 CLI 范围/返航/恢复行为和新准备/读写合同。
- `logs/acceptance/mapping_session_parameters_20261112.xml`：60 项通过，含原进程所有权、参数一致性、失败拒绝；与上一集合有重叠，不相加。
- `logs/acceptance/installed_mapping_room_profile_20261112/report.json`：通过。域147、本机通信、合成雷达/TF，实际启动不变的 v7 安装版 SLAM。通过 GetParameters 从真实进程读回上述四个值；产生地图与 TF，确认上下文并退役，子进程和执行器清理完成，/cmd_vel 无发布者。
- 该隔离实验的四轮、最终输出、生产者及授权事实仍是注入的假输入，不能当作实车停车链证据。
- 统一检查：`logs/acceptance/foundation_mapping_session_plan_20261112/report.json` 已通过，`complete/all_passed/source_unchanged` 均为 true。框架678、运行管理230、任务313、其他组件627、建图123项；离线语音、故障矩阵、7包构建及9项隔离ROS预览通过。报告 SHA-256：`c6a032013475f9948fc94b0f60cbef585878ec9d35f2e6cf5a26a3d285fdc2fb`。测试过程中仅补充文档，源码清单前后一致；定向集合与统一集合重叠，不相加。

## 下一段必须完成的接入

1. 将常驻底盘、雷达和最终出口与每次 SLAM/Nav2/任务进程分开，由同一 Runtime 跟踪。当前整栈互斥仍保留。
2. 将新会话配置关联原 Runtime ticket、已确认的 live mapping session 和有效参数摘要；用原生产者账本、执行器健康通道和取消/回收流程启动任务级 RoomMapper，不能再启动第二份 bringup。
3. 完成正式 server/Manager 的 execution_guard、现场确认凭证、上下文以及 map_room 路径。当前 map_room 候选授权依旧拒绝未实现接入。
4. 成套验证保存、任务结束、SLAM 退役及下一轮准备，然后生成新安装发布，完成实际加载证明、激活与回退。

这些项目完成前，不放开新版 Action 运动，不将 W1—W6 标成全部完成；现有业务入口不因配置准备拆分而自动切换到候选控制链。
