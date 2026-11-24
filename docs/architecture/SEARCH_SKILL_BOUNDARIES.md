# 当前搜索技能边界与冻结范围

更新：2026-11-10。下表区分默认两帧生产路径与显式历史严格路径；不要把后者的居中、深度或目标地图坐标要求重新用于普通寻物。

本文件描述现有实现，不宣称已提供独立ROS Action服务器。任务的进程适配入口不变；网页与语音仍提交同一任务请求，不能直接绕过门控调用局部动作。

| 能力 | 当前入口/输入 | 完成依据 | 取消与失败 |
|---|---|---|---|
| 搜索与返航编排 | `SearchMission.run`，本轮冻结路线、出发位姿、时间预算 | 分开记录搜索结束原因、返航验证和编排结束 | 每实例只执行一次；异常直接交给原执行器停止清理，不自动开始新运动 |
| 前往观察点 | run_object_search.go → NavigationTransport/NavigationGoalLedger，map坐标中的x/y/yaw及本轮目标UUID | Nav2成功、四轮停止、位姿误差校验 | 任务门控持续检查；取消导航后确认终态与停车；失败退出到清理流程 |
| 默认观察 | `inspect → TwoFrameConfirmer` 的本轮锁定结果，经 `skills.observe_target()` 返回 | 两个不同的新鲜源帧、指定类别、共享策略阈值0.35；不要求目标居中 | 观察本身不保存照片；相机数据过期仍按原门控处理；不读取历史目标位置 |
| 默认照片 | `skills.save_visual_evidence → VisualEvidenceSkill.run → EvidenceWriteJob` | 本轮确认对应的第二张原图，缺失时仅回退到第一张；写入结果与进程清理独立确认 | 同任务单次尝试；导航须已结束，真实停轮校验独立执行；写盘/缺图可报告照片失败后按原条件返航，门控/超时/清理不确定进入总停止路径 |
| 显式历史严格路径 | `inspect → observation_decision → capture_object/require_photo` | 旧居中、深度、时间和坐标规则 | 只在显式 strict 策略下保留；未迁移为默认照片技能，不代表完成其进程清理改造 |
| 返航 | phase=return后go(home) | 原任务出发点位置朝向校验、停止确认 | 返航失败单独归类；不自动换出发点或清底盘故障 |
| 整体取消 | 任务管理器请求取消，执行器finally清理 | 取消请求不等于停车；以停止证据为准 | 没有停止证据时优先报告STOP_UNVERIFIED |

共享结果以framework.result_contract.normalize为准。执行器保存的failure、网页呈现和结构化异常摘要使用相同分类；旧日志仍可经文字适配读取，不批量改写历史证据。语音识别是请求入口，播报软件已提供，实际扬声器仍待验收。

## 默认生产调用链

```text
TaskManager → 原有寻物进程 run_object_search
  → SearchMission（当前生产编排，单次调用）
    → 原地观察 → 未观察视角 → 本轮地图检查 → 返回本轮出发点
    → observe_and_save（只做观察/保存的顺序组合）
    → SearchSkills.observe_target → inspect → 本轮 ConfirmationEvidence 或 None
    → SearchSkills.save_visual_evidence → VisualEvidenceSkill.run
      → guard → 导航无待处理目标 → 新鲜四轮停止 → guard
      → 已锁定原图 → 可选深度/图像时刻TF → 唯一照片工作进程
      → 持续 spin/guard → 清理确认 → guard → 写入结果
  → 当前地图检查 → return_to_departure → 位置朝向检查
  → 独立最终停车/清理 → 原有结果合同
```

`tools/skills/search_mission.py` 已接入生产，不同于仍隔离的 `search_flow.py` 候选。它在导航启用前复制本轮路线及出发位姿，只使用当前任务的 `ViewLedger`，不读取历史瓶子、旧观察点或历史停车位置。导航、观察、返航检查、暂停与停轮仍通过原有受信回调执行，没有创建新 ROS 入口。

时间预算在每个新视角及候选中断后的补发目标之前检查；进入返航预留时段后不再启动新视角。已经锁定的两帧证据仍可完成照片保存，受原有总时限和照片超时限制；并不保证一次较长导航会恰好在预留时刻结束。返航前先切换返航阶段，再检查安全状态与地图，校验不通过不发返航目标。

新增 `search_sequence.search_end_reason` 为 `target_confirmed`、`return_budget`、`route_exhausted` 或 `return_only`；异常中断可能仍为空。它不是成功或覆盖率判据。`sequence_finished` 只表示正常编排步骤走完，最终停车仍读独立清理证据；返航已验证但后续暂停/停轮失败时可保留 `returned=true`，不能据此称整个任务成功。地图标签现为YAML、PGM、posegraph、data的组合散列；PGM兼容字段另保留。任务同时核对已观察到的SLAM发布端GID，但不证明SLAM内存地图或定位精度。

`VisualEvidenceResult(photo, warning)` 仅表示照片分支，不能代替识别、返航或停车结果。照片技能不创建第二个 TaskManager，不发布速度，不调用新 Nav2 目标；其回调由同一执行器绑定，不向网页或模型暴露直接调用入口。生产 ROS 适配保留在执行器中，图像选择、等待、写入和清理由可离线运行的技能统一管理。

单次尝试在进入时占用，失败不自动重试；跨任务/类别被拒绝。确认数据进入技能后深拷贝，等待原图时新消息不能改写正在保存的证据。开始失败或后续异常中已创建的 job 保留给外层清理；清理未证实时不能当作普通写盘失败继续返航。保留单一 I/O 线程回收工作进程的实现。

当前仍是进程内同步技能边界：任务身份与回调来自可信执行器；没有实现完整运行世代、相机硬件 session、内存地图身份或独立 Action 授权。`two_frame_evidence.py`、`locked_evidence_adapter.py`、`search_flow.py` 等仍属隔离候选，不能因本次拆分而开启其运动能力。旧 `legacy` 委托选项与 `delegate` 均调用同一新版默认照片技能，不是回退到旧生产源码的开关。

监督器/exploration/state保留原字段，增加status_schema_version=2及ready_error_code。新执行器优先读取原生代码，旧监督器继续保留兼容适配。ready_error_code是当前就绪原因，不是完整暂停历史；reason仍用于现场排查。门控检查顺序、阈值和动作保持不变。

## 本轮冻结

暂不增加搜索算法、自由任务规划、大模型、相机点云避障或新的运动入口。不要为接口形式统一而一次替换现有go/inspect循环。将来需要独立技能调用时，再逐步抽取执行层并验收取消语义。

## 尚需验收

1. 正常启动后的静止检查：监督器v2状态、实际参数、地图身份、TF及数据新鲜度。此前参数采集服务不可用不算通过。
2. 经用户允许运动后：新版建图保存返航、寻物拍照返航、取消停车，各做有记录的集中回归。
3. 需要PC核对显示与现场停车；离线测试不能代替。

只完成上述验收后才可将本版列为整车已验收版本。目前是软件候选版，未提交Git。

## 定位与准备交接补充

见[2026-11-09记录](../acceptance/MAP_BUNDLE_AND_PLANNING_20261109.md)。生产任务将preflight收据绑定到执行器，不因节点同名而接受不同发布端；同一发布端内部重定位仍需独立处理。规划后的整组地图复查发生在启用导航前，磁盘读取期间继续spin；取消不再等待规划线程join。此前历史测试的PGM版本口径保留在原报告中，不能与当前组合版本混用。


## 导航目标身份

`NavigationTransport`已接入生产，包裹原ActionClient，使用真实goal_uuid并给本轮导航调用编号。原go/候选中断/返航/最终清理都通过同一个客户端句柄运行。Nav2终态只更新导航账本，不写 `stopped_verified=true`、不授予下一任务控制权。旧目标回调不能更改新目标；未解决提交不能因调用方丢掉本地变量而被覆盖。

该模块不启动线程、独立Action服务器或第二个控制入口。仍由原任务管理器发任务、原执行器检查门控，原轮反馈及暂停状态证明停止。见[本次接入记录](../acceptance/NAVIGATION_TRANSPORT_20261110.md)。
