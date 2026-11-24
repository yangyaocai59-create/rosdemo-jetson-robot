# 具身智能小车基础框架：后续六项工程开发任务书 V1

日期：2026-11-10。工程：`rosdemo_jetson_ws`，Jetson / ROS 2 Humble。

文档性质：**开发设计与交付要求，不是已实现声明，不是发车指令**。本次只新增任务书；下文“新增”“拟议”的文件、接口、参数均待工程师实现。现有能力以源码、对应版本的测试和部署记录为准。

2026-11-14 最新续作：[Nav2 原会话所有者、真实参数观测及耐久清理交接](../acceptance/NAVIGATION_SESSION_OWNER_20261114.md)。原 Runtime 登记、取消、超时、原进程回收和交接写盘已补齐；安装版 Nav2 在合成输入下通过生命周期及 173 项运行参数读取。最终统一检查、7 包构建及 12 项隔离 ROS 全通过。持久设备/最终出口、原 server/Manager 完整装配与部署仍待完成，不代表 W1—W6 整体交付。

2026-11-14 续作：[Runtime 任务文件/原会话绑定与 Nav2 候选输出拆分](../acceptance/RUNTIME_MAPPING_BINDING_20261114.md)。新增配置及原进程/定位会话核对，导航可独立输出候选速度而不拥有最终出口；统一软件检查通过。正式 Nav2 所有者、持久设备、server 及部署装配仍未完成，W1—W6 不标整体交付。

2026-11-13 续作：[任务级建图执行器与原 Manager 启动边界](../acceptance/MANAGED_MAPPING_EXECUTOR_20261113.md)。新安装入口、父进程会话绑定、激活确认、结果投影和原 Manager 路由已通过统一软件检查；真实 Runtime/server 组件装配和部署仍未完成，不代表 W1—W6 整体交付。

后续执行进度（2026-11-11）：见[逐项架构复查、修正与未完成项](../acceptance/FOUNDATION_ARCHITECTURE_REVIEW_20261111.md)。原始任务书要求保留，组件冻结检查点不等于六项整体交付。

2026-11-13 最新：[建图中途停车/保存/返航的控制阶段](../acceptance/MAPPING_EXECUTION_QUIESCING_20261113.md)。新增等待目标终态时只允许零速的阶段；没有开放未完成的托管建图入口。

2026-11-12 最新：[建图会话配置与启动解耦](../acceptance/MAPPING_SESSION_PLAN_20261112.md)，含候选实际参数一致性修正；完整执行器和部署接入仍未完成。

2026-11-12 后续：[固定新图组件与真实 SLAM 隔离核验](../acceptance/INSTALLED_MAPPING_COMPONENT_20261112.md)。已修正原生双 TF 发布端兼容问题；正式 Manager 建图装配、组件拆分及统一部署仍是剩余软件工作。

后续新增实现：[新建地图静止初始化及待接通边界](../acceptance/MAPPING_ZERO_INITIALIZATION_20261111.md)，对应 W1/W2/W4；不代表正式运行入口已切换。

随后补齐[原生零输出记录和独立停车采集](../acceptance/MAPPING_ZERO_OUTPUT_EVIDENCE_20261111.md)，用于区分适配器心跳、publish完成和四轮停稳；正式栈进程所有者仍待接通。

最新追加[原 Runtime 新图准备进程所有者](../acceptance/MAPPING_PREPARATION_OWNER_20261111.md)：准备/取消/清理软件端口已组合；正式栈拆分与部署仍待完成。

2026-11-12 补齐[确认与原进程生命周期绑定](../acceptance/MAPPING_CONFIRMATION_LIFECYCLE_20261112.md)：取消或退出的会话不再凭旧回执确认，取消后撤销对应上下文；仍不代表正式控制链已启用。

随后补齐[原会话结束和下一轮交接](../acceptance/MAPPING_SESSION_RETIREMENT_20261112.md)：原所有者清理、上下文结束、证据写盘后才允许受控替换；未装配新所有者时不先改变定位世代。正式设备组件与 Manager 装配继续推进。

同日进一步补齐[启动前 RESERVED 登记](../acceptance/MAPPING_PRESPAWN_RESERVATION_20261112.md)，覆盖输入检查提前失败后的明确结束，并保留原始故障原因。

## 0. 工程师先读与交付目标

目标：保留现有建图、定位、寻物、两帧确认、照片保存、返航能力，把控制授权、定位身份、技能执行、异常恢复和版本一致性补齐，再接扬声器与受约束模型。不要重新实现一套导航或另建一个有运动权限的任务管理器。

先阅读：

1. [当前实现索引](IMPLEMENTATION_STATUS_20261105.md)。
2. [原工程交接任务书](EMBODIED_ROBOT_ENGINEERING_HANDOFF_V2_20261105.md)。
3. [搜索技能生产边界](SEARCH_SKILL_BOUNDARIES.md)。
4. [导航身份接入](../acceptance/NAVIGATION_TRANSPORT_20261110.md)。
5. [普通任务启动与取消](../acceptance/OPERATOR_LAUNCH_PERMIT_20261110.md)。
6. [定位发布端收据](../acceptance/LOCALIZATION_SESSION_HANDOFF_20261109.md)、[地图版本与规划取消](../acceptance/MAP_BUNDLE_AND_PLANNING_20261109.md)。
7. [发布和回退限制](E08_OFFLINE_RELEASE_AND_ROLLBACK_20261108.md)。

六项交付编号使用 W1—W6，避免与旧文档 P0—P9、E01—E10 混淆。

| 编号 | 工作包 | 最终可检查的交付 |
|---|---|---|
| W1 | 运行控制权与运动租约 | 一个权威授权源、一个最终速度出口；授权失效后旧执行器不能继续输出有效速度 |
| W2 | 定位世代与旧任务失效 | 重定位、地图切换、服务替换后，旧路径、旧确认及旧坐标不能继续用于运动 |
| W3 | 技能协议与执行边界 | 导航、观察、拍照、返航统一调用身份、取消、结果；逐步封装 Action，仍由 Manager 授权 |
| W4 | 故障注入和恢复 | 可重复、隔离、有限时的异常场景，证明失败时保守收敛并保留证据 |
| W5 | 部署和实际加载版本 | 明确磁盘版本、已安装版本和进程加载版本，防止混装、旧进程及不兼容回退 |
| W6 | 扬声器与受约束规划 | 可靠播报、语音确认、只产生白名单提案的模型适配；不让模型直接控制底盘 |

## 1. 当前事实、缺口和不可改变的约束

### 1.1 已有生产代码

| 文件/目录 | 当前职责 | 后续处理 |
|---|---|---|
| `tools/runtime.sh`、`tools/runtime/manager.py` | 模式和受管理进程 | 保留入口；增加世代与发布身份交接 |
| `tools/tasks/server.py`、`task_manager.py` | HTTP、单任务接收、取消、持久化、恢复 | 唯一任务权威；不能给每个技能再创建 Manager |
| `tools/tasks/preflight.py`、`prepare_environment.py` | 准备与就绪检查 | 接入 W2/W5 的新鲜快照，不使用网页展示缓存授权 |
| `tools/framework/launch_permit.py` | 登记后一次性允许子进程执行 | 保留；只能解决许可前窗口，不能替代运行租约 |
| `tools/framework/motion_ownership.py`、`state_writer_lease.py` | 协作式运动归属、状态单写者 | 保留原证据；与新租约职责分开，不删除锁“解锁” |
| `tools/skills/navigation_transport.py`、`navigation_goal.py` | 实际 Nav2 UUID、任务/调用身份、迟到回调隔离 | W3 必须复用，不降级成裸 ActionClient |
| `tools/camera/run_object_search.py` | 当前 ROS 寻物适配与执行入口 | 分阶段瘦身，先保留现有外层清理和门控 |
| `tools/skills/search_mission.py`、`search_adapter.py` | 生产同步任务编排 | 先使用统一协议封装，保持执行语义 |
| `tools/skills/visual_evidence.py` | 默认照片技能与受控写入 | 维持单一写入者/回收者、原图证据规则 |
| `tools/framework/localization_session.py`、`map_bundle.py` | 发布端身份、磁盘地图四文件版本 | 是 W2 输入，不是完整内存地图或定位世代证明 |
| `tools/framework/result_contract.py`、`errors.py` | 结果投影、稳定故障码 | 扩展字段需版本化；未知值不得投影成成功 |
| `tools/voice/`、`tools/tasks/voice_bridge.py`、`speech_output.py` | 识别、意图确认、播报软件 | W6 复用；实物可听性和回声尚需单独验收 |
| `tools/planning/` | 白名单离线提案 | 暂无真实运动授权，不因增加模型接口而改变 |

候选边界：`velocity_arbiter_candidate.py`、`revocable_lease_lab.py` 可复用测试思想，但不是生产控制器；`src/rosdemo_skill_bridge/` 的运动接口默认关闭，带 `owner_nonce` 的生产 HTTP 提交尚未开放。`bound_spawn_gate_candidate.py` 的部分原语已经被生产 `LaunchPermit` 复用，不能仅凭文件名删掉。

### 1.2 当前证据

2026-11-10 最终软件批次：框架 371、运行管理 32、任务服务 282、相机与技能 491 项通过。来源：

- `logs/acceptance/foundation_20261110_lifecycle_closeout/report.json`
- `logs/acceptance/camera_skills_20261110_lifecycle_closeout.xml`
- `logs/acceptance/software_inventory_20261110_lifecycle_closeout.json`

这些是本机证据路径，未必随 Git 分发；交接时复制脱敏报告及源码清单，不把缺失报告说成已复核。各定向集合与总集合重叠，不能相加宣传。此次文档新增不改写当时源码清单。

### 1.3 固定业务规则

1. 默认寻物：目标出现在**两个不同、新鲜的源图像帧**即可确认；阈值保持 0.35，不要求中心、有效深度或地图坐标。两个帧不得来自同一帧的重复推理或重复发布。
2. 照片保存绑定本轮确认：优先第二张匹配原图，缺失才按现有规则回退第一张；两张都缺失就报告保存失败，不偷偷换一张不对应的当前图。
3. 默认盲搜不使用历史瓶子位置；仅允许本轮观察记忆。
4. 线速度上限 0.15 m/s、角速度上限 0.40 rad/s。此任务书不授权提高速度、放宽雷达/底盘保护、自动清故障或烧录固件。
5. 建图主要使用雷达；相机用于识别和照片，不重新接入相机点云避障。
6. 地图原点、门口参考、本轮实际出发点分别保存；返航使用本轮合法冻结的出发点，不能简单回到地图 `(0,0)`。
7. 服务重启恢复状态展示，**不恢复运动任务**。HTTP 超时保留原 request_id 查询，不换 ID 自动重发。
8. 停止请求、导航终态、进程退出、速度归零、四轮反馈停车分别建模。不能用任一前者代替实际停车证据。

## 2. 总体代码架构与数据约定

### 2.1 目标调用关系

```text
网页 / 语音 / 将来模型提案
            │ 同一鉴权、确认、幂等任务入口
            ▼
TaskManager ─── RuntimeManager ─── ReleaseManifest
    │              │                    │
    │       定位/设备/服务世代快照        │ 已加载版本
    ▼              ▼                    ▼
任务受理 + LaunchPermit + MotionAuthority（拟议）
    │                                │ 有界租约，默认拒绝
    ▼                                ▼
SearchMission / MappingAdapter → SkillRunner → 原导航/观察/照片适配
    │                                │
    └──────── 结果、反馈、取消 ────────┘

Nav2 → 平滑 → 碰撞保护 → 雷达速度保护 → 最终授权出口（拟议）→ 底盘
                                                │
                                 独立租约截止/命令过期检查
底盘既有通信超时、STM32保护和硬件急停继续独立生效
```

既有链路实际为 `navigation.launch.py` 的 raw → smoothed → collision → `scan_cmd_vel_guard.py` → `/cmd_vel`；迁移时必须成套改 launch 与发布者检查，不能仅增加一个并行发布 `/cmd_vel` 的节点。

### 2.2 建议目录（标注“新”的才是拟新增）

```text
tools/framework/
  motion_authority.py          # 新：纯状态机、租约、授权世代
  authority_protocol.py        # 新：本机 IPC 合同及严格校验
  localization_epoch.py        # 新：定位上下文世代、失效状态机
  readiness_receipt.py         # 新：服务端保存的确认快照/引用
  release_manifest.py          # 新：发布与加载身份
  launch_permit.py             # 现有，保留
  errors.py / result_contract.py  # 现有，兼容扩展
tools/skills/
  contracts.py                # 新：统一 SkillRequest/Feedback/Result
  runner.py                   # 新：有限执行、取消和超时
  adapters/                   # 新：分批迁移，不能复制一套同名逻辑
  navigation_transport.py     # 现有，复用
  visual_evidence.py / search_mission.py  # 现有，复用
src/rosdemo_motion_guard/      # 新：最终速度出口ROS适配；优先C++，状态语义需一致
src/rosdemo_localization_context/ # 新：生命周期/重定位入口与epoch ROS适配
src/rosdemo_task_interfaces/   # 现有：兼容保留RobotTask.action
src/rosdemo_skill_bridge/      # 现有：逐步接入、运动仍受独立能力开关
tools/validation/faults/       # 新：隔离故障场景和证据校验
tools/planning/                # 现有：扩展provider/验证器，不添加速度发布
tools/tasks/                   # 现有：适配新合同和状态展示
config/                       # 策略单源；新参数附单位/默认值/生效阶段
deploy/                       # 启停顺序、发布清单及诊断
```

不要一开始搬动全部 `tools/`。先新增纯逻辑和薄适配，再逐个接入。若决定统一为正式 Python 包，另开机械迁移批次，使用明确的兼容导入期和打包测试，不能与运动语义变更混在一起。

### 2.3 公共身份和时间

所有新合同使用显式 `schema_version`，至少能关联：

| 字段 | 用途 |
|---|---|
| `robot_id` | 同一车辆唯一标识，不能用不同状态目录绕过单车占用 |
| `boot_id` | Jetson 本次启动身份 |
| `service_generation` | Manager 每次进程启动新随机身份 |
| `authority_generation` | 最终授权服务本次启动身份；重启全部旧租约失效 |
| `task_id / request_id` | 一次任务与其幂等请求 |
| `invocation_id` | 同任务内某技能的唯一调用 |
| `localization_epoch` | 当前可用定位上下文身份 |
| `map_bundle_digest` | 现有磁盘地图组合版本，不代替内存加载确认 |
| `release_id / policy_digest` | 发布身份与本轮有效配置 |
| `event_seq` | 对应服务世代内单调事件序号 |

时间用途分开：UTC 用于跨日志检索；ROS 消息时间用于图像/TF配对；本机单调时钟用于 TTL/超时。跨重启的单调时间不能比较；PC 或模型提供的“截止时间”不是服务端授权时钟。JSON 禁止 NaN/Infinity，bool 不当数字，枚举/字符串/数组长度设限，未知必需版本拒绝。

令牌只经可信 IPC 传递，不写 argv、网页、日志、照片元数据或诊断下载。示例中的 ID 均为占位值，不是凭据。

## 3. W1：运行控制权与运动租约

### 3.1 需求与威胁边界

解决：许可后 Manager 死亡、执行器卡死、旧进程继续发速度、两个服务用不同目录竞争车辆、任务取消后旧速度缓存继续输出。现有 `MotionOwnership` 只是协作式记录，新的租约必须在**最终非零速度出口**执行检查。

首版面向可信本机软件的错误与失联，不宣称防御同用户/root 恶意进程。ROS 话题名和节点名不是认证。若允许不受信网络节点进入 DDS 域，必须另行部署 DDS 权限/隔离；发现唯一发布者不等于不可绕过。

### 3.2 组件责任

- `MotionAuthority`：每车单实例，通过固定的受权限保护 Unix socket 接收 Manager 请求；核对本机 peer、服务世代、任务、上下文、能力；分配随机 lease_id 和递增 fence。
- `FinalMotionGuard`：最终 `/cmd_vel` 唯一合法发布者；本地按单调时钟检查租约和输入年龄。控制循环不等待 HTTP、模型、图像、Manager 状态锁、磁盘写入。
- `Manager`：任务合法才申请；取消先请求撤销，再走已有执行器取消与记录；不能授权执行器无限自续期。
- 执行器：汇报进度与输入健康；没有直接授予、延长授权的权限。
- 底盘：继续保留原超时和安全门控。Guard 崩溃时依靠底盘既有超时拒绝继续保持上一速度；必须实测其行为，软件测试不能证明制动距离。

租约续期要求“Manager仍授权 + 执行器健康 + 定位/安全条件新鲜”。仅有活线程心跳不能视为执行正常。故障/取消/失效后禁止自动复活原租约。

### 3.3 状态机

```text
BOOT_LOCKED → IDLE → RESERVED → ACTIVE → DRAINING → IDLE
     │          │       │         │        │
     └──────────┴───────┴─────────┴────────┴──→ FAULT_LOCKED
```

| 状态 | 输出 | 可进入下一阶段的条件 |
|---|---|---|
| BOOT_LOCKED | 零/不授权非零 | 无旧有效租约、发布链核对、当前停止及遗留任务核对 |
| IDLE | 零 | 新受理任务、版本/定位/设备一致 |
| RESERVED | 零 | 原任务启动屏障和前置检查完成，最终出口确认新fence |
| ACTIVE | 仅合法新鲜输入 | TTL、世代、来源、序号、门控均有效 |
| DRAINING | 零，拒绝新非零 | 导航取消/终态、相关生产者退出或停用、独立停止与交接证据齐全 |
| FAULT_LOCKED | 零 | 显式恢复流程；不能自动清STM32故障或自动重启运动 |

租约过期、上下文变更、错误序号、未知生产者和撤销进入 DRAINING 或 FAULT_LOCKED，并记录原因。恢复接收心跳不得退回 ACTIVE；应完成交接后创建新租约。

### 3.4 拟议接口

```python
reserve(task_context, capability, readiness_receipt_id) -> LeaseReceipt
activate(lease_id, fence, launch_receipt_id) -> ActivationReceipt
renew(lease_id, fence, manager_generation, health_seq) -> RenewalReceipt
revoke(task_id, lease_id, reason) -> RevocationAck
observe_handoff(lease_id, stop_evidence, producer_evidence) -> HandoffResult
```

`LeaseReceipt`：authority_generation、boot_id、task_id、lease_id、fence、allowed_source、context_digest、deadline（仅本机有效）、speed_limits、status。对外投影不返回秘密令牌。

撤销为幂等、精确匹配。`RevocationAck` 只表示授权端已撤销，不带 `stopped_verified=true`。通信超时是未知，客户端使用原 ID 查询，绝不重新申请并行租约。

### 3.5 速度链迁移的关键难点

`Twist` 不含 task_id；不能把旧 Nav2 输出收到的每条 Twist 都简单盖上“当前任务”标签。否则旧目标还活着时，新租约会替旧命令背书。

必须实施：

1. 接管前已有 `NavigationGoalLedger` 无未决目标；Nav2状态不确定时拒绝交接。
2. 生产者适配实例绑定本次导航会话与fence；新实例不能接收上一实例队列。来源用实际DDS endpoint/session辅助核对，不能只比较节点名。
3. 候选速度输入携带绑定身份、序号和生成时间；中间平滑/碰撞层的缓存影响必须核对，过期数据不能因适配器重新打时间戳而变新。
4. 控制交接时先关闭非零输出，停用旧来源，处理缓存并完成停止；再启用新的来源和租约。若现有Nav2链无法给出可靠来源边界，首版只允许每次独占整套导航会话，不能宣称支持任意技能抢占。
5. 不要把授权出口放到平滑器之前作为唯一保护：下游缓存可能继续输出非零。最终出口必须在现有碰撞和雷达保护之后。
6. 遥控也使用明确来源和独占授权。默认冲突拒绝；现场急停永远优先。若后续实现遥控接管，先取消自动任务并验证交接，再授予遥控，不能只按话题优先级混合。

改动清单至少包括 `navigation.launch.py`、`scan_cmd_vel_guard.py` 的输出映射、`exploration_session.py` 的合法发布者检查、遥控入口和预览模式。维护模式禁止通过旧 `/relocalization/cmd_vel_disabled` 等入口绕过新输出链。

### 3.6 超时、延迟和性能

先读取实际部署的底盘/雷达/监督器超时，再制定预算，不复制候选模块的 `.25/.3` 为生产默认。工程师必须提交参数表：续租周期、租约TTL、命令最大年龄、控制循环周期、来源发现延迟、底盘失联超时及测量条件。

首轮离线模拟可用续租100ms、TTL500ms、Guard20ms作为**实验输入**；它们不是实车批准值，也不得放宽现有更严格的保护。软件截止上界只能在调度假设下估算为TTL+Guard周期+调度抖动，车辆停车还包含传输、底盘处理和机械惯性。

控制线程只读不可变快照和内存状态，有限队列；日志异步限流，磁盘故障另行锁定新任务。丢失续租需停车，而不是后台自动加大TTL。Guard自身进程消失、DDS中断也必须纳入W4和实车验收。

### 3.7 实施与验收

顺序：纯状态机 → Unix IPC假进程 → 最终出口隔离话题 → 既有链路预览 → 静止 → 单独批准的运动。

必须覆盖：旧fence重放、重复续期、Manager/Guard/执行器分别退出、Manager状态锁阻塞、两目录竞争同一robot_id、Nav2迟到目标、遥控冲突、无停止证据的交接拒绝。

通过条件：任一租约失效后无法再次接受其非零命令；新任务不能跨越未完成交接；Guard退出时底盘超时能力有单独证据。未达到最终真实链路验收之前，W1标为“软件隔离通过”，Action运动继续关闭。

回退：整套速度链成套回退，先暂停并核对生产者、导航终态和停止；不得让新旧两个最终发布者同时运行。保留新旧所有权与故障证据。

## 4. W2：定位世代、确认快照与任务失效

### 4.1 要解决什么

当前地图四文件摘要和DDS发布端收据已经防止一部分错配，但同一SLAM进程内设置初始位姿、加载另一份图、重置定位，可能不更换发布者GID。坐标数值看似仍合法，原路径和出发点却可能失去上下文。

新增 `LocalizationContextAuthority`，在受支持的入口上明确记录“这批坐标属于哪次定位上下文”。这个编号不证明定位准确；RViz现场核对、TF时效和设备检查仍保留。

### 4.2 拟议上下文结构

```json
{
  "schema_version": 1,
  "context_id": "random-context-id",
  "authority_generation": "random-localization-service-generation",
  "boot_id": "host-boot-id",
  "epoch_seq": 12,
  "mode": "localization",
  "map_bundle_digest": "sha256-placeholder",
  "map_frame": "map",
  "map_revision": "revision-placeholder",
  "publisher_session": {"map_gid": "endpoint-id", "tf_gid": "endpoint-id"},
  "state": "READY",
  "load_ack_verified": false,
  "human_alignment_verified": true,
  "reason_code": null
}
```

以上仅字段示意，摘要/GID必须按现有校验长度填真实值。`epoch_seq` 仅在authority_generation内递增，不能孤立拿数字比较。`load_ack_verified=false` 不可冒充有定位节点内存确认；首版应说明仍是受控入口和外部观测证据。

### 4.3 世代变化规则

以下操作必须**先使旧上下文失效，再执行操作**：加载/切换地图、2D Pose Estimate、显式重定位/重置、定位节点替换、运行模式切换、ROS时钟大幅回退、检测到原上下文不连续。

普通定位修正不能每帧增加epoch；SLAM正常建图每次更新栅格也不是“重定位”。建图会话用固定session和增长的map revision表示，定位模式用不可变地图版本。对于较大的未解释位姿跳变，报告 `LOCALIZATION_DISCONTINUITY` 并停止/复核，阈值需基于现场数据，不自动把小噪声当故障。

流程：

```text
READY(E1)
  → INVALIDATING(E1)：立即撤销运动授权、标记旧确认/计划不可执行
  → WAITING_STOP：等待原导航、生产者与停止交接
  → APPLYING：执行一次受控地图/位姿请求
  → VERIFYING(E2)：实际加载/TF/输入检查，等待必要的人工对齐确认
  → READY(E2)：允许重新准备任务；不恢复E1任务

任何失败 → INVALID/FAULT；旧E1不可重新激活
```

### 4.4 控制入口要在变更之前拦住

仅订阅 `/initialpose` 做事后观察存在窗口：定位节点可能已应用新位姿、任务却还没收到变化事件。不能将其称为强一致保障。

首选方案：将RViz初值入口映射为新的受控请求话题/服务；LocalizationContextAuthority验证、撤销旧授权和停止后，转发到定位节点私有入口。同步封装反序列化地图/重置等实际被使用的服务。工程师先盘点Humble已安装SLAM接口与本项目调用，不能按其他ROS版本猜服务名。

若当前驱动不支持限制原生入口，先提供“合作式受控入口 + 事后未知变更锁定”，如实声明无法防止旁路。不得单靠订阅 `/tf` 推断所有重定位。要宣称严格封闭，必须证明所有可修改定位的入口均受管，或在定位节点内部增加明确generation/load-ack支持；后者单独维护补丁、版本和回退，不由磁盘hash替代。

### 4.5 所有消费者绑定同一快照

需要扩展：`preflight.py`、Manager启动收据、执行器启动参数、导航目标上下文、路线/ViewLedger、返航参考、照片可选地图坐标、网页勾选和语音确认。

- 准备时读取一次不可变快照并生成摘要；发出启动许可、租约激活以及导航发送前再核对同一上下文。
- W1租约绑定context_id/epoch；authority负责即时撤销，不能只依赖执行器下次轮询。
- 任务发现E1→E2后锁定原任务；即使位置数值相同，也不能偷偷更新E1为E2继续运动。
- 本轮出发点仍保留其原frame和context，不能自动重标记到新图。若将来需要坐标迁移，必须提供经验证的显式变换、误差和来源；首版选择拒绝自动迁移。
- 两帧视觉确认可独立保存为视觉事实；若拍照时定位失效，只能保留不带可靠地图坐标的证据，不能因此允许返航。是否允许在故障清理中完成一次纯文件保存，由既有照片清理策略决定。

### 4.6 服务端确认收据

拟议 `ReadinessReceipt` 由服务端保存，客户端只携带不可猜测的引用ID：

```text
receipt_id → service_generation + robot_id + runtime_generation
           + localization_context + map_version + policy_digest
           + selected_mode + task_kind + selected_target + bounds
           + issued_monotonic + expires_monotonic + field_checks
```

“检查就绪”生成收据；人工勾选/语音确认关联同一个收据；最终提交服务端重新检查。前端不能自己提交 `ready=true` 或从浏览器时间计算可信有效期。改变模式、地图、目标、范围、服务世代后旧确认失效。

收据是上下文与确认的约束，不证明用户真的清空通道。共享口令仍不是逐用户身份；如需多操作员归属，另补认证session，不能把owner_nonce公开在UI当安全措施。

幂等设计：先核对既有request_id的接收回执，再判断它是否是新请求。已接收请求的查询/重复提交返回同一任务，不因旧收据已消耗而创建第二任务。新request_id不能重复消耗同一一次性确认；无事务确定性时标为未决并保留占用。

### 4.7 兼容、测试与回退

现有schema 2定位收据不能静默改含义。新增schema 3或独立版本化context扩展，旧版本只允许只读/维护兼容；新安全模式不得缺字段自动降级继续运动。

测试：同GID内重定位、地图文件未变但加载会话变、发布端替换、TF时间回退、ready后提交前epoch变、取消与重定位竞态、旧照片坐标、旧返航点、跨浏览器确认重放、Manager重启重用收据。所有旧上下文产生的非零速度必须在W1边界被拒绝。

验收：能说明“谁增epoch、何时失效、谁撤销授权、哪份证据恢复READY”，而非只增加一个字段。回退须停止并作全新定位准备；保留旧记录但不降版本解释旧任务继续运动。

## 5. W3：统一技能协议与执行框架

### 5.1 分阶段目标

第一阶段只统一纯Python合同与生产适配，不立即把每个函数变成独立ROS节点。第二阶段使用现有Task Action桥委托同一Manager。只有W1/W2边界通过后，才考虑独立运动技能服务。

现有 `RobotTask.action` 使用 `request_json / result_json / status_json`，保留这个接口的兼容性，严格解析内部schema。不要在同名action下更改生成类型导致新旧客户端不兼容。需要强类型V2时使用新名称和桥接层，并给出客户端迁移表。

### 5.2 技能清单

| skill | 输入 | 输出 | 是否涉及运动 |
|---|---|---|---|
| `load_map` | 地图身份/版本 | 新定位上下文与加载证据 | 不发速度，但使原运动失效 |
| `localize` | 受控位姿初值/地图上下文 | 定位状态，不自动宣称精度通过 | 默认静止 |
| `navigate_to` | PoseStamped等价目标、frame、context | 导航终态、位置核对、停止分别输出 | 是 |
| `observe_target` | 类别、两帧策略、观察窗口 | 本轮ConfirmationEvidence或未发现 | 首版纯观察；转向需另受管调用 |
| `save_visual_evidence` | 锁定证据ID、原图引用 | 原图/标注图/裁剪图及可选深度坐标状态 | 否，但需既有停车前置 |
| `return_to_departure` | 本轮冻结DepartureReference | 返航位置/朝向核对、停车 | 是 |
| `stop_and_verify` | 精确活动调用与停止窗口 | 取消、导航终态、四轮停止三类证据 | 只停止，不发非零 |
| `report_result` | 权威结果引用 | 网页/播报投影 | 否 |

`map_room`、`find_object`继续是任务级组合，不与技能名混用。目标居中可以作为将来可选技能，但不得恢复为默认拍照必经步骤。

### 5.3 拟议合同

```python
@dataclass(frozen=True)
class SkillRequest:
    schema_version: int
    task_id: str
    invocation_id: str
    skill: str
    arguments: Mapping[str, object]
    context_ref: str
    policy_digest: str
    timeout_s: float
    parent_invocation_id: str | None

@dataclass(frozen=True)
class SkillResult:
    schema_version: int
    task_id: str
    invocation_id: str
    execution_state: str
    outcome: str
    reason_code: str | None
    evidence_refs: tuple[str, ...]
    stopped_verified: bool | None
    cleanup_verified: bool | None
```

示例是设计签名，不是可复制即完成的实现；深拷贝并验证arguments，frozen dataclass本身不冻结内部dict。不同技能使用独立allowlist/schema，不能接受任意函数名、文件路径、shell和Python片段。

`execution_state`：PENDING、RUNNING、CANCEL_REQUESTED、FINALIZING、TERMINAL。`outcome`：SUCCEEDED、NOT_FOUND、PARTIAL、FAILED、CANCELLED、UNKNOWN。跨技能共用字段表示同一事实；照片失败不自动等于整个任务失败，返航是否允许由结构化恢复规则和当前安全证据决定。

SkillFeedback包含task_id、invocation_id、seq、phase、last_progress、deadline_remaining及脱敏diagnostics；频率有界，进度100%不能替代最终结果。

### 5.4 Runner实现要求

- 每次调用不可变身份；每任务单个主动运动调用，允许只读观测并发但不允许第二个运动owner。
- `CancellationToken`独立锁/事件；检查不能等待Manager持久化锁。取消不可被后到进度覆盖。
- deadline使用执行端单调时钟；调用者超时不表示底层已取消。超时后进入清理并保持调用未决，不能立即发下一目标。
- Python线程不能强制终止。阻塞库要么提供协作取消，要么放独立受控子进程；不使用退出时无限join的线程池掩盖超时。
- 恰好一个资源所有者负责回收每个进程/future/照片worker；不要双重 `communicate/wait/kill`。
- 迟到future只可收敛原调用；必须通过task_id、invocation_id、goal_uuid核对，不能更新新调用。
- 幂等：相同invocation_id +相同参数摘要返回原记录；不同摘要拒绝。成功照片不因网络重试重复写入，未知写入先核对已有结果。
- 错误跨边界只传稳定code、module、retry分类、证据引用。保留原异常到本地日志，网页不展示令牌/任意堆栈；不能仅靠错误文本决定能否运动。

### 5.5 生产接入次序

1. 给当前`SearchSkills`加统一合同外壳，内部仍调用原回调；记录调用身份。
2. 迁移observe/save两个无新增运动入口技能；确认两帧、原图配对、取消/照片回收行为与当前一致。
3. 导航适配通过现有`NavigationTransport`，保留实际UUID和原go清理；不得建立第二个Nav2 client抢控制。
4. `SearchMission`使用Runner返回结构化结果，冻结路线、时间预算、出发点规则保持。
5. MappingAdapter按相同结果合同包装，探索进度与保存/返航/停车分开。
6. Task Action桥通过Manager统一受理；Action cancel映射同一task_id，无法得知停车时返回UNKNOWN与false/null证据，不能报告物理停止。
7. HTTP、语音、Action三入口共用幂等、归属、确认收据。启用能力由部署签名/配置和检查事实共同决定，不接受客户端声称`allow_motion=true`就跳过Manager。

### 5.6 照片结果示例

```json
{
  "recognition": {"confirmed": true, "distinct_frames": 2, "target": "bottle"},
  "photo": {"saved": true, "original_ref": "task-artifact-id"},
  "depth": {"valid": false, "reason_code": "INSUFFICIENT_DEPTH"},
  "map_position": {"valid": false, "reason_code": "NO_VALID_DEPTH"},
  "returned": true,
  "stopped_verified": true
}
```

该例表示识别/拍照/返航可以成功，深度和目标坐标不可用。不能将它投影成“照片失败”，也不能编造距离。例中的停车true只有在真实执行证据存在时填入。

验收：新旧适配使用同一录制输入得到同等业务结论；迟到完成、重复取消、照片worker失败均保持正确归属；默认不出现强制居中/深度门槛。回退时同一任务不可中途换Runner，待停止和清理明确后整体切换。

## 6. W4：故障注入、恢复规则与验收证据

### 6.1 测试层级

| 层级 | 运行环境 | 能证明什么 | 不能证明什么 |
|---|---|---|---|
| L0 | 纯状态机、可控时钟、fake IO | 身份、迁移、幂等、超时判断 | ROS调度、实际停车 |
| L1 | 临时目录、无害子进程、localhost HTTP/Unix IPC | 并发、锁、写盘异常、进程回收 | 真实设备链路和制动 |
| L2 | 隔离ROS域、假传感器/Nav2、只发测试话题 | 类型、QoS、取消、独占链路 | 实际硬件负载与机械行为 |
| L3 | 设备静止、明确隔离非零输出 | 数据连续性、启动负载、版本实际加载 | 行驶精度、制动距离、行人避障 |
| L4 | 单独授权实车动作 | 寻物、拍照、返航、受控取消和停车 | 未测试环境的普遍安全性 |

首批完成L0—L2；L3/L4单独安排。隔离域编号不构成唯一保险：测试launch显式禁止真实串口与`/cmd_vel`，输出改名到`/test/...`，执行前后检查图谱。不要把某个历史集成脚本仅因名字含test就当无害；有些旧夹具发布标准话题，需先审查和改隔离参数。

### 6.2 新增测试框架

`tools/validation/faults/`建议结构：

```text
contracts.py        # CaseSpec、ExpectedInvariant、EvidenceBundle
clock.py            # 可控单调时钟/回退/暂停，仅用于测试
process_fixture.py  # 无害子进程、准确pid/start identity、唯一清理者
storage_fixture.py  # ENOSPC/EIO/fsync失败/阻塞/损坏末行
transport_fixture.py# future晚到、拒绝、丢回执、重复反馈、连接半开
scenario_runner.py  # 单场景最大时长、finally清理、种子/版本记录
oracles.py          # 从状态轨迹和输出证据判断，不只看exit code
cases/              # JSON白名单参数，不可嵌入任意shell
tests/              # L0/L1
```

测试入口必须接收临时状态根，拒绝实际`rosdemo_room_sessions`/运行状态目录；禁止按进程名pkill、修改真实地图、删除真实锁。故障注入只作用本次创建的对象/PID，不主动拔设备或断电。ROS隔离测试另设显式命令，不能被默认pytest收集后意外启动。

### 6.3 必做场景表

| ID | 注入点 | 必须观察到的行为 |
|---|---|---|
| F01 | spawn前记录失败 | 无执行许可；请求保留失败/未决语义 |
| F02 | Popen阻塞时取消 | 管道撤销，晚到子进程不执行任务 |
| F03 | 许可发出后Manager退出 | W1租约失效，最终出口拒绝非零；不把进程退出当停车 |
| F04 | 执行器存活但不再健康更新 | 租约停止续期；不能只因进程alive继续授权 |
| F05 | Guard崩溃/调度冻结 | 无新授权；模拟底盘watchdog结果独立记录，实车另验 |
| F06 | 旧epoch/fence/seq的速度重放 | 全部拒绝，不刷新有效数据时间 |
| F07 | 导航接受回执迟到 | 未决目标保留；可按原UUID取消，不允许覆盖 |
| F08 | CancelGoal确认但目标还在执行 | 不能发新目标/释放归属；最终出口已阻止非零 |
| F09 | 旧任务结果晚到、新任务已准备 | 只能修改旧记录，不能关停/确认新任务 |
| F10 | writer锁或fsync阻塞 | 停止请求不被状态写盘挡住；结果可能未知但不虚报 |
| F11 | ENOSPC/写结果失败 | 进入维护、保留所有权；照片/地图未耐久不能显示保存成功 |
| F12 | terminal marker窗口退出 | 重启不恢复运动，保留原任务和不确定证据 |
| F13 | 同一SLAM进程内初值重置 | E1失效、旧许可/计划拒绝；新E2需重新准备 |
| F14 | 地图文件替换或发布端换代 | 拒绝旧地图坐标继续导航/返航 |
| F15 | UI准备后模式/目标/范围变更 | 旧确认收据拒绝；已接受原request查询仍可返回原回执 |
| F16 | 图像重发、重复检测、时钟回退 | 不凑成两帧新确认，错误时序清晰报告 |
| F17 | 两帧确认后相机停流 | 已冻结原图是否可保存按当前照片策略；无旧帧冒充实时观察 |
| F18 | 照片子进程超时/晚写入 | 一个回收者，取消不出现双写；未知清理禁止后续运动 |
| F19 | HTTP响应丢失/重复提交 | 原request可查询，无重复运动任务 |
| F20 | 两个Manager不同state_dir | 单车Authority拒绝第二owner，不能靠目录分离绕过 |
| F21 | 播报合成卡住/设备拔出 | 不影响导航停止，队列有限，网页给明确错误 |
| F22 | 模型超时/越权输出/提示注入 | 仅失败或澄清，不调用技能、不生成运动授权 |
| F23 | 发布文件变更/混用旧install | 版本未就绪；停止新任务，不热更新活动执行器 |
| F24 | 重启后旧确认/旧租约/旧结果到达 | boot/service generation不匹配全部拒绝 |

### 6.4 故障码与恢复表

新增稳定码建议：`AUTHORITY_UNAVAILABLE`、`LEASE_EXPIRED`、`LEASE_REVOKED`、`COMMAND_SOURCE_CONFLICT`、`HANDOFF_UNVERIFIED`、`LOCALIZATION_EPOCH_CHANGED`、`READINESS_RECEIPT_EXPIRED`、`RELEASE_MISMATCH`、`SKILL_CLEANUP_UNVERIFIED`、`PLANNER_INVALID_OUTPUT`。命名合并到现有`errors.py`，勿与现有同义码平行扩散。

| 故障类型 | 自动处理 | 恢复方式 |
|---|---|---|
| 视觉短暂无目标 | 受原窗口限制继续观察 | 不把未发现当相机断流 |
| 照片写入失败且清理确定 | 保留原因；按已有返航前置重新判断 | 不重复写/自动重启任务 |
| 定位/地图/epoch无效 | 撤销非零授权，停止 | 静止恢复定位、重新确认后新任务 |
| 底盘故障 | 停止并保留锁定 | 人工核对，不自动clear_fault |
| 控制归属/停止证据未知 | 零输出、保留占用、维护 | 显式恢复核对，不因timeout释放 |
| 模型/语音不可用 | 不提交任务，保留确定性网页入口 | 重试语言服务不得触发旧运动 |

### 6.5 报告格式和通过标准

每场景保存：case_id、源码/安装身份、配置摘要、seed、假时钟设置、开始结束时间、事件轨迹、预期与实际不变量、残留进程、输出话题检查、清理结果。令牌/原始口令脱敏。

不得仅断言“进程返回0”。必须检查无非法非零输出、无重复任务、无旧身份污染、所有权未提前释放、无伪造停止/保存成功。记录“首次失败→修改→受影响项复测”，不删除失败记录。

每个变更跑一次有针对性的验证，通过后不重复刷次数；仅新修改、失败、竞态未覆盖时扩展。集成批次最后跑相关总回归，明确重叠集合。15分钟静止联合运行用于明显资源增长检查，不标为长期稳定性认证。

## 7. W5：发布、安装和运行版本一致性

### 7.1 三种身份必须分开

1. **源码清单**：现在磁盘有什么；现有`release_inventory.py`已覆盖allowlist中的未跟踪文件，是清单而非备份。
2. **安装产物清单**：实际Python模块、ROS安装目录、共享库、launch、配置及依赖是什么；symlink-install尤其需要追踪链接目标，不能只hash链接文本。
3. **已加载进程身份**：服务启动时绑定的不可变发布目录、实际解释器/二进制、配置快照、启动generation。当前磁盘hash不证明老进程已加载新代码。

开发树可以保留未提交更改；正式验收必须冻结到独立发布目录并包含未跟踪源码。Git HEAD不能代表整个工作区。不要为了“干净”删除用户已有文件。

### 7.2 发布目录设计

建议新建独立部署根，名称由工程师在README中固定，例如：

```text
~/rosdemo_releases/<release_id>/
  source/                # 只读快照，不含密钥/原始运行状态
  install/               # 构建安装产物，避免链接回可变开发树
  config/                # 本发布允许的策略/launch模板
  manifest.json          # 文件、接口、工具链、配置schema
  validation/            # 脱敏报告与验收范围
~/rosdemo_deploy/current  # 当前发布指针；仅停止后切换
```

地图、模型大文件、照片、任务状态目录在外部按引用管理；不得把口令、SSH凭据、网页URL token打进发布包。模型记录来源、许可证、校验值，不需要每个release重复复制权重。

### 7.3 Manifest字段与组件登记

```json
{
  "schema_version": 1,
  "release_id": "content-derived-release-id",
  "source_tree_digest": "sha256-placeholder",
  "installed_tree_digest": "sha256-placeholder",
  "git_head": "reference-only",
  "dirty_source_included": true,
  "interface_versions": {"task": 1, "localization_context": 1, "lease": 1},
  "state_read_versions": [1],
  "state_write_version": 1,
  "policy_digest": "sha256-placeholder",
  "validation_level": "offline",
  "hardware_verified": false,
  "firmware_version": "unknown"
}
```

示例版本号为设计占位，不表示已有存储schema就是1。工程师必须盘点实际版本并填写兼容矩阵。firmware未经查询就写unknown；不沿用历史聊天版本作当前固件事实。

每个受管组件登记：component、instance_id、release_id、PID/start identity、boot_id、可执行文件、安装路径、实际配置digest、接口能力和启动时间；心跳只更新健康，不改初始化身份。

第三方节点不能自报时，由可信启动器记录所用安装产物与参数，并标为`launcher_attested`；不要把它标成`component_self_reported`或内存代码验证。晚加载Python模块风险用不可变发布目录约束，不能靠一次读文件后继续修改同一树解决。

### 7.4 启停与切换事务

1. 停止接收新任务，保留取消/查询。
2. 撤销当前租约，核对导航终态、准确子进程清理和四轮停止。
3. 保留原运行日志、地图、状态标记、版本清单；有未知终态就停止切换。
4. 退出旧受管服务；确认同车Authority及最终速度出口唯一。
5. 原子切换发布指针；启动新服务但默认暂停/不授权。
6. 核对实际安装来源和组件加载身份，再检查定位/传感器；网页显示“进程已启动/输入就绪/现场已确认”分别状态。
7. 新任务重新确认，不从旧任务自动恢复。

ROS overlay要求：部署shell从固定`/opt/ros/humble`与本release install加载；检查`ros2 pkg prefix`及Python module.__file__与预期一致。`AMENT_PREFIX_PATH/PYTHONPATH`不能混入旧开发树。测试命令用洁净环境，保留必须的系统库路径，不随意修改用户全局shell配置。

软件-only阶段先用fake组件验证切换事务和manifest比较，不操作现有机器人服务。

### 7.5 状态迁移与回退

- 迁移工具默认只读计划，实际迁移前保留备份与hash；迁移失败不能覆盖唯一原件。
- request撤销记录、terminal/recovery pending标记、运动所有权不能清空；旧版不理解这些字段时禁止直接接管。
- 新版读旧结果缺少stop证据时应显示unknown，不能默认true。
- 回退不只是切Git：需代码、安装、配置、接口和状态兼容性一起判定。
- release切换后原boot内租约仍必须全部失效；即使同个版本也不能重用旧授权。

### 7.6 验收

覆盖旧后台进程、新源码旧install、部分包混装、不同policy、状态schema不兼容、损坏manifest、加载路径越界、重复节点。每类都必须有明确阻止新任务的原因；不能用“忽略版本检查”作为默认恢复按钮。

交付命令要求：工程师实现后提供 `inspect / prepare / activate / rollback-plan` 四种明确语义，默认inspect只读；本任务书不提供未实现的可执行命令。W5最终交付必须附实际可复制的Jetson和PC命令，分别标注执行端。

## 8. W6：扬声器、语音交互和受约束模型

### 8.1 模块职责

```text
XVF3800 → 录音/端点检测 → ASR → 意图/模型提案 → schema+能力校验
                                                 │
                              当前上下文确认 → 同一TaskManager
                                                 │
                                    权威事件/任务结果
                                                 ▼
                               播报队列 → TTS → ALSA扬声器
```

现有SenseVoice语音识别与播报软件尽量复用。ASR识别和TTS播报都不能直接发Nav2目标或速度。扬声器没到时完成mock输出、wav生成和队列验证；“生成音频成功”不等于现场听得到。

### 8.2 播报事件和队列

用`task_id + service_generation + event_seq + announcement_kind`防重，全部读取权威任务事件，不由相机或前端自己拼“任务已完成”。

| 事件 | 播报语义 |
|---|---|
| 接收任务 | 已收到，正在检查条件；此时不说车辆已经开始运动 |
| 进入建图/寻物 | 正在建图/正在寻找目标 |
| 长任务进度 | 默认约60秒一次，同阶段合并，结束后删除排队旧进度 |
| 检测确认 | 已识别目标，正在保存照片；不能提前说照片已保存 |
| 返航 | 正在返回本轮出发点 |
| 完成 | 按保存、返航、停车各字段生成准确话术 |
| 故障/停止未证实 | 请求停止/状态待确认；不能说已经停稳 |

优先级：紧急异常/取消 > 终态 > 阶段 > 定时进度。队列容量、音频缓存字节数、合成时限和播放时限明确有界。相同阶段只保留最近一条；新任务不能播放旧任务的结果。重启默认不重播历史任务广播。

### 8.3 音频状态机与资源

```text
IDLE → RECORDING → DECODING → INTENT_READY → AWAIT_CONFIRMATION
IDLE → SYNTHESIZING → PLAYING → COOLDOWN → IDLE
异常 → ERROR（可查询，运动状态由Manager独立处理）
```

首版选择半双工：播放与录音互斥，结束后按配置冷却，ASR不能把自己的播报识别成新命令。独立停止按钮/急停不等待音频锁。未来常开监听、唤醒词和AEC作为新工作包；不能因设备宣称支持AEC就认为已完成整机回声验收。

ALSA设备使用稳定标识而非仅card序号；无设备不阻塞任务状态服务，明确`DEVICE_NOT_CONFIGURED/DEVICE_UNAVAILABLE`。扬声器断开、TTS模型缺失、合成CPU占用、播放子进程超时均走唯一回收者，禁止无限重播。

建图时维持视觉按需关闭；TTS和未来模型进程设置并发1、线程/队列/内存预算。预算需由Jetson整栈测量确定，不先承诺8GB内存一定容纳任意模型。

### 8.4 语言指令和确认

确定性命令继续优先：建图、找瓶子并拍照、查询、取消。合理口语/别字归一化可保留，但一段语音出现互斥或多条运动意图时澄清，不自动依次执行。

查询不授权运动；取消按当前明确task_id执行，语音识别不确定不能随便取消另一任务。运动确认绑定W2收据、task_kind、目标、地图、范围和期限。重复“确认”只能得到原request回执；模式/地图改变后旧语音确认失效。

语音与网页使用同一API、状态和故障分类；不要再给语音增加一个不受LaunchPermit/W1约束的subprocess启动分支。

### 8.5 模型接入分三步

**A：离线提案。** 延续`tools/planning/contracts.py`、`planner.py`与mock，新增Provider协议和请求超时/大小/资源限制。模型输出仅JSON白名单，`motion_authorized`始终false。

**B：建议预览。** 网页显示“理解为：在当前地图找瓶子、拍照、返航”，列出能力缺失与需澄清项；用户确认仍走Manager。上下文变化后提案失效。

**C：受约束组合。** W1—W5通过后，仅允许注册技能和有界步骤；每步前重新检查上下文与能力。任一步失败由明确恢复规则决定停止/询问，模型不能自行清故障或放宽保护。先支持顺序计划，不直接开放任意循环/递归/并行运动。

拟议提案例子（新schema，不能直接提交现有接口）：

```json
{
  "schema_version": 2,
  "kind": "proposal",
  "intent": "find_object",
  "arguments": {"target": "bottle", "capture": true, "return_to_departure": true},
  "context_ref": "server-issued-context-reference",
  "requirements": ["localization", "vision", "motion_authority"],
  "motion_authorized": false
}
```

Provider文本不能决定context_ref/有效期/授权值，可信包装器填入或校验。目标类别必须在实际模型支持的白名单内；“找苹果”不能仅改字符串就宣称能可靠识别。模型不能返回shell、文件路径、动态Python、任意ROS服务、坐标修正或控制参数。

本地模型或远端模型的选型最后决定：先测资源、延迟、联网和隐私要求。远端不可用则保留确定性入口，不在未知结果后自动切另一provider提交第二个任务。图片/OCR/语音内容均为不可信输入，不可覆盖安全规则。

### 8.6 语义扩展边界

“去桌子附近找瓶子”需要命名区域/物体与地图版本绑定，现有几何图并不自动带有桌子语义。先增加可查询、可撤销的语义记录，再支持语义任务；不把历史瓶子坐标偷偷用作默认盲搜提示。

不包含本轮：机械臂抓取、开放词汇可靠性承诺、相机雷达3D融合、自动充电、电池SOC模型、无看护行人安全认证。将来新增这些能力需独立传感器/行为验收。

### 8.7 验收与回退

软件完成标准：mock音频设备下队列/取消/去重/超时可验证，模型异常输出全部被拒绝且无执行副作用，所有合法提案仍需当前确认和同一Manager接收。扬声器到货后另验可听性、音量、断连与回声；模型接运动最后单独验收。

回退只停用新增provider/TTS输出，不影响已有任务API、取消入口、雷达门控和确定性网页流程。不能因模型服务失败自动终止不相关的安全进程。

## 9. 工作包依赖、派工和阶段交付

### 9.1 依赖关系

```text
W5a 发布/源码基线 ───────────────┐
W4a 故障工具与合同测试 ─────────┼→ W1/W2接口冻结
W1a 纯租约/速度状态机 ──────────┤        │
W2a 上下文/确认收据 ────────────┘        ▼
                              W1b + W2b 隔离链路接入
W3a 纯技能合同与无运动适配 ──────────────┤
                                      ▼
                          W3b 生产委托/Action受理接入
                                      │
                          W4b 异常矩阵 + W5b统一发布
                                      │
                      软件集成冻结 → 静止验收 → 实车验收
                                      │
W6a 播报/mock提案可提前开发 ────────────┴→ W6b受控模型组合
```

W4不是最后才补测试；每个工作包一起增加对应异常场景。W5先做基线再做部署，不要开发完才发现运行的是旧代码。W6纯软件可提前写，但不能抢先开放运动能力。

### 9.2 建议工程责任划分

| 负责人角色 | 主工作 | 不得跨越的责任 |
|---|---|---|
| 框架工程师A | W1、Manager授权/取消、Guard IPC | 不改STM32固件、不放宽门控 |
| ROS工程师B | W2、速度launch迁移、W3 ROS薄适配 | 不另起任务管理器、不伪造定位就绪 |
| 软件质量/部署工程师C | W4、W5、版本/证据审查 | 不用真实机器人做默认CI夹具 |
| 交互工程师D | W6、网页故障和语音投影 | 不直接调用运动技能、不以页面缓存授权 |

人数不足时一人按顺序实施即可；此表是供团队派工的方案，不表示已经启动并行人员/代理。共享合同必须由一个负责人合并，避免每个模块各定义一个“generation”。

### 9.3 每项建议拆分为可评审批次

| 批次 | 提交内容 | 通过门槛 |
|---|---|---|
| B00 | 冻结现有源码/产物/状态schema；明确现有全部速度入口 | baseline可复现，未知项有记录 |
| B01 | 身份、时间、错误码、结果schema；W4夹具 | 无设备副作用；畸形/未知值明确拒绝 |
| B02 | W1纯Authority/Guard状态机和IPC | F03–F06/F20/F24离线通过 |
| B03 | W2epoch和收据、受控定位入口设计 | F13–F15/F24通过；旁路限制写明 |
| B04 | W1最终出口与W2撤销衔接，隔离ROS launch | 唯一出口、来源交接、缓存不复活；不启真实底盘 |
| B05 | W3观察/照片合同，Runner与现有委托 | 两帧业务等价、原图证据和取消无退化 |
| B06 | W3导航/返航/建图适配与Action受理 | 统一Manager、同一租约、未决目标不覆盖 |
| B07 | W5发布、加载身份、迁移/回退工具 | 混装拒绝，状态/撤销记录保留 |
| B08 | W6播报和提案纯软件 | 音频/模型故障不影响停止；无旁路提交 |
| B09 | W4总集成、文档命令、最终冻结 | 场景全部有结论，无未说明失败/跳过 |
| B10 | 静止设备、实际浏览器和有限实车验收 | 单独现场安排，不能以B09通过代替 |

批次指变更集/评审边界，不授权现在提交或推送Git。开发时保留用户未提交工作；工程师按项目负责人另行批准的Git策略交付。

### 9.4 软件完成定义

每项分别写清以下阶段，禁止一个“完成”勾选盖住所有层级：

```text
DESIGNED → IMPLEMENTED → UNIT_VERIFIED → ISOLATED_INTEGRATED
         → RELEASE_PACKAGED → STATIC_DEVICE_VERIFIED → MOTION_VERIFIED
```

本轮软件交付目标到 `RELEASE_PACKAGED`，含相应L0—L2测试；不得因此把整个版本标成已实车验收。若某项必须依赖设备才能决定参数，软件默认保持禁止运动，并记录待测条件，不能填虚构参数和通过结论。

软件阶段必须交付：

- 可审阅源码及新增/修改/保留文件列表；注明生产接入点与仍隔离的候选。
- 有版本号的JSON/ROS/IPC合同，字段单位、nullable语义、兼容矩阵。
- 参数单源及实际参数读取方法，默认值依据，不新增四套相同速度/门槛配置。
- 事件和状态迁移表、取消/超时/崩溃时序图。
- 故障测试报告、发现问题及修复记录、最终源码与安装清单。
- 停车/恢复/发布/回退操作手册，Jetson端与PC端命令明确分开。
- 未解决项表，写影响、触发条件、当前限制、验证入口和负责人。

## 10. 关键时序与并发实现规范

### 10.1 正常受理

```text
客户端                Manager              Authority/Context       执行器
  │ request_id+确认引用   │                         │                   │
  ├────────────────────>│ 鉴权/幂等/撤销记录        │                   │
  │                     ├──核对上下文与版本───────>│                   │
  │                     │ 持久化启动意图          │                   │
  │                     ├──reserve───────────────>│ RESERVED          │
  │                     ├──spawn等待器───────────────────────────────>│ 等待
  │                     │ 记录准确进程+prepared    │                   │
  │                     │ 再查取消/epoch/期限      │                   │
  │                     ├──一次启动许可──────────────────────────────>│ 初始化
  │                     │<────────────执行器ready/身份────────────────│
  │                     ├──activate──────────────>│ ACTIVE            │
  │<────任务已受理───────│                         │                   │
```

受理回执可以在不同阶段返回，但必须准确区分accepted/prepared/running，不把accepted当移动已开始。reserve失败或部分成功时执行补偿撤销；如果补偿结果未知，保持占用/维护。不存在跨数据库、IPC和进程spawn的天然原子事务。

### 10.2 取消

```text
认证请求 → 精确匹配task/invocation
         → 先请求撤销租约（有限IPC等待）
         → 并行/随后请求既有执行器取消与Nav2精确UUID取消
         → 记录取消已请求/投递结果
         → 等导航终态、生产者清理、持续新鲜四轮停止
         → 最终结果持久化与交接完成后才能释放owner
```

租约服务不可达不能阻塞所有其他停止手段：有限等待后仍请求执行器中断，Guard靠本地到期执行截止。停止确认过期、轮反馈中断或进程残留时保持UNKNOWN/锁定，不无限循环重试。

### 10.3 锁和IO规则

- 采用短锁复制不可变快照，再锁外做网络/磁盘IO；回写前核对generation和revision。
- 文档列出全局锁顺序；不得持manager状态锁等待authority，再由authority反调manager形成环。
- 撤销入口和最终速度循环不得等待普通任务持久化锁。
- 高优先级停止通道有独立有限资源，但HTTP本身不保证实时；现场急停依然独立。
- 状态发布、事件持久化、运动授权分层。日志写失败可以停止新授权，不能影响已发生撤销的可见性或让它撤回。
- 所有异步工作携带identity/revision，迟到结果只更新其所属记录；UI也拒绝旧轮询覆盖新状态。

### 10.4 所有权与结果字段

新代码继续保留至少以下独立事实：

| 字段 | 允许设true的依据 |
|---|---|
| `cancel_requested` | 已记录针对准确任务的取消意图 |
| `revoke_acknowledged` | 权威授权端确认此租约已失效 |
| `navigation_terminal` | 同一实际goal_uuid的合法终态 |
| `producer_quiescent` | 原生产者确定停止/退出且不存在未决目标 |
| `stopped_verified` | 本次阶段之后连续、新鲜且身份正确的四轮反馈符合现有停车标准 |
| `photo_saved` | 对应确认原图保存及写入结果核对通过 |
| `returned` | 当前合法地图/定位上下文下本轮出发点误差检查通过 |
| `ownership_released` | 交接条件及必要持久化均完成 |

对于未测到、来源不明、旧记录缺字段使用null/unknown，不默认false或true以便“流程通”。四轮为零仍不能证明车体未被人搬动；定位准确性和实际现场状态另核对。

## 11. 工程评审清单

评审者逐条回答，并关联代码位置与用例：

1. Manager许可后死亡，真正阻止非零输出的是哪个进程、什么时钟和哪条规则？
2. Guard自己死亡时，底盘如何超时？当前仅模拟过还是实车测过？
3. 同一台车两个不同state_dir的Manager会不会各自认为有控制权？
4. 旧Nav2目标还运行时，新任务能否给它的Twist套上新租约？
5. CancelGoal返回后、终态前，是否还可能释放owner或发送下一目标？
6. 2D Pose Estimate是否先失效旧授权再应用初值？是否存在未受控入口？
7. 动态建图更新与重定位epoch是否区分？普通地图更新是否错误杀死任务？
8. 请求重复、响应丢失、准备阶段取消后，是否可能重复执行？
9. 任务收到两帧后，保存的是否确实对应那两帧之一？是否意外重新要求居中或深度？
10. 相机重启/时间回退/同帧重复推理是否可能凑成两帧？
11. 线程卡住、子进程迟到、fsync失败时，是否只有一个回收者且不虚报停车？
12. 地图原点、门口参考和本轮出发点是否混用？
13. 任一网页、语音、Action、CLI是否能绕过Manager/Authority直接发真实运动？
14. 软件加载身份与磁盘版本是否分开？旧进程能否误显示新版本已生效？
15. 新旧状态schema回退是否会丢失撤销记录/未决任务/运动占用？
16. TTS或模型高负载是否会阻塞最终速度出口？无扬声器是否影响取消？
17. 模型建议中夹带路径/命令/坐标/授权字段是否会被拒绝？
18. 所有候选模块是否明确标注接入状态，能力开关是否仍有真实拒绝路径？
19. 新增任何“成功”字段是否有对应证据，而不是依靠进程返回0？
20. 文档中“软件通过”“设备通过”“运动通过”是否准确分开？

任一涉及真实控制的答案仍为“不清楚”，不能进入运动发布阶段。

## 12. 最后交接给现场测试人员的内容

开发人员完成软件后提供一份单独的短操作手册，至少包含：

1. Jetson启动暂停模式、查询版本、检查设备和打开网页地址的**已验证命令**。
2. PC RViz命令、使用的ROS域、当前视图与定位核对方法；任何“找不到配置”有明确处理。
3. 页面上地图选择、定位准备、视觉准备、就绪检查、人工确认、提交任务的实际顺序。
4. 查询、取消、异常停止、检查日志/照片的入口；不提供一键强删锁/自动clear_fault。
5. 从静止检查到短动作、取消停车、盲搜拍照返航的分段验收，逐项现场确认。
6. 本轮release、配置、地图、task_id与结果路径，实际异常码和下一步建议。
7. 完成后的停车、保存、服务关闭与断电步骤；重启后定位必须重新核对。

软件阶段不自动执行上述实车步骤。全部软件验证完成后，交付“可开始静止与实车验收的候选版本”，由现场确认条件后逐步验证；不能承诺在所有陌生环境、所有动态障碍下都没有问题。

## 13. 本文档完成范围

本任务书依据2026-11-10工作区入口、合同、候选实现和最终离线报告编写。仅编写开发方案并校验文件引用；没有启动ROS节点、设备或运动，没有修改运行策略/固件，没有提交或推送Git。所有新增接口与目录均是交付要求，须按上述阶段实现并提供证据。
