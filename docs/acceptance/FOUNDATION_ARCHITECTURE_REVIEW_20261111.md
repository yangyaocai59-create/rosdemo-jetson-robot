# 六项工作包进度与代码边界复查

日期：2026-11-11。对应任务书：`docs/architecture/FOUNDATION_NEXT_SIX_WORK_PACKAGES_V1_20261110.md`。

## 结论与范围

现有单一 TaskManager、显式运行控制接口、独立停车证据、定位世代、技能合同和版本证据的职责划分可继续使用。本次复查发现并修正了五类具体问题；这不是整个工程不存在软件问题的证明。

六项工作包尚未达到整体 `RELEASE_PACKAGED`。之前的 v7 是部分组件的冻结检查点，不是正式入口完整接通的版本。本次只修改工作区和运行无设备的测试；没有激活安装版本、启动实车节点、发送运动、修改固件或提交 Git。

## 逐项对照当前进度

| 工作包 | 已有实现及证据 | 尚欠的软件交付 | 实体条件 |
|---|---|---|---|
| W1 控制授权 | Authority/IPC、独立最终出口、原 Manager 组合、来源与交接检查；v7 有隔离组合检查 | `server.py` 的 Manager 未装配 execution_guard；launch 默认 legacy；新图初始化不支持受控零速准备。不能把可注入组合端口当成正式部署已启用 | 最终部署的底盘超时、撤销后实际停车仍须验收 |
| W2 定位身份 | 定位世代、受控操作网关、服务端单次确认收据的纯逻辑和隔离验证 | 收据未贯穿正式网页/语音受理；所有入口和消费者还没有成套绑定同一世代；新图不能借用旧地图身份 | 当前实车对齐需要新鲜定位及人工核对 |
| W3 技能边界 | 统一 Runner/合同、原寻物编排、建图与寻物共享实际导航 UUID 边界 | 完整建图技能编排及正式 Action 受理迁移未完成；Action 运动仍默认关闭 | 不用旧寻物成功记录代替新装配版本验证 |
| W4 故障与恢复 | 有离线故障矩阵、取消/失联/旧上下文测试、隔离 ROS 组合记录 | 随 W1/W2/W5 的实际装配补对应端到端故障场景；当前假设备覆盖不等于全部部署故障已覆盖 | 硬件故障、制动效果另测 |
| W5 发布身份 | v7 源码与安装清单、18 包构建、8 项隔离检查；本次只读复核仍一致 | `foundation_release.py activate` 仍明确拒绝激活；正式停止交接、兼容状态、原子切换、加载登记和回退事务未接通。本次工作区补丁也尚未形成新冻结版本 | 后续验证实际加载版本，不仅检查磁盘 |
| W6 音频与规划 | 音频互斥/有界清理、受确认约束的白名单提案和假模型接口 | 正式入口与 W2 收据统一、运行模式及资源装配仍待补齐；不能当作已接入真实模型和完整语音闭环 | 扬声器可听性、回声和整机资源需后测 |

代码核对入口：`tools/runtime/managed_control.py`、`tools/tasks/server.py`、`tools/framework/readiness_receipt.py`、`src/rosdemo_localization_context/`、`src/rosdemo_skill_bridge/`、`tools/foundation_release.py`、`tools/planning/task_gateway.py`。

## 本次发现与直接修正

### 1. 准备阶段慢回调绕过初始化截止时间

文件：`tools/framework/preparation_supervisor.py`。

原实现核对输入采样后的截止时间，但执行器就绪探测返回后没有复核；即使探测越过准备时限，只要租约尚有效，就可能调用激活。激活回调晚返回也可能被标为准备成功。

现对就绪探测、最终 Manager 授权检查、激活完成分别检查单调时间和原截止时间，授权在探测期间撤销时拒绝激活。超时/时钟回退进入既有撤销与取消流程，不延长租约、不修改阈值。

边界：Python 不能强制中止任意阻塞回调；仍由独立 Authority TTL 和最终输出截止兜底。此补丁不证明操作系统实时调度能力，也不以回调返回代替实际停车。

### 2. 有效标志接受了数字 1

文件：`tools/runtime/control_observations.py`。

原 scan/odom/TF 通过字典相等比较有效性，Python 中 `1 == True`、`1.0 == True` 会接受错误类型。现核对精确字段，并要求 `valid is True`。畸形新观测继续锁定错误；不把新的接收时间当成源数据时间。

### 3. 时钟回退后确认记录容量可被绕过

文件：`tools/framework/readiness_receipt.py`。

时钟回退清除未决确认，但保留已消费 request_id 用于幂等查询。原容量只数 rows，重复回退可让 requests 历史记录继续增长。现将已消费请求与未消费确认一起计入上限；不删除旧请求来换取新授权容量。旧请求查询仍返回原 PREPARED 记录，`motion_authorized` 始终 false。

### 4. 音频进程退出与清理事实混用

文件：`tools/tasks/owned_audio_process.py`；复核调用者 `voice_bridge.py`、`speech_output.py`。

原清理函数在 TERM 后 communicate 收割 leader，随后仍向原数字 PGID 发 KILL；且正常返回仅证明 leader 回收，调用者随即记清理成功。这样既存在组号复用窗口，也不能证明子进程已全部退出。

现实现：

- 仅处理原 start_new_session 的 Popen，核对 pid 和进程组身份。
- TERM 到 KILL 之间不 poll/wait/communicate；独占回收者保留未收割 leader，避免该 PID 被复用。
- 已被 communicate 收割的 leader 不再收到任何组信号；原组仍存在则报告清理未确认。
- KILL 后回收原 leader，并有限等待独立进程组消失。信号发送成功不能充当退出证据。
- 清理失败抛出明确异常，调用者维持 `_audio_cleanup_verified=False`；录音共享状态保持 ERROR，不能继续占用音频设备。不会影响运动取消的独立链路。

采用原 0.7 秒 TERM 宽限，回收和组退出各最多等待 1 秒；不会无限等待后代退出或按进程名杀进程。残留僵尸或无法查询组也保守视作未确认，不伪造可用状态。

### 5. 音频测试读取 /proc 的消失竞态

文件：`tools/voice/tests/test_audio_process_lifecycle.py`。

进程在读取 stat 时消失既可抛 FileNotFoundError，也可抛 ProcessLookupError。测试辅助函数现在处理这两种情况；PermissionError 等不可观察情况仍抛出，不误当停止。此项是测试工具修正，和上一项生产清理修正分别记录。

## 验证与版本归属

先保存新增用例在旧实现上的失败，再修改实现：

- `logs/acceptance/foundation_architecture_review_before_20261111.xml`：11 失败、39 通过，覆盖准备超时/时钟、有效标志类型和 /proc 消失。
- `logs/acceptance/foundation_receipt_capacity_before_20261111.xml`：1 失败、10 通过，复现确认历史容量问题。
- 首轮修正定向记录 `foundation_architecture_review_fixed_20261111.xml`：61 通过。
- 音频定向记录 `foundation_audio_cleanup_review_20261111.xml`：32 通过，含无害真实进程的超时、抢占、退出回收；不调用相机、麦克风或扬声器。

补充最终授权复核和两种音频调用者异常传播用例后，统一软件记录见 `logs/acceptance/foundation_architecture_review_final_20261111/report.json`。以完整报告及其源码前后清单为最终准据，定向测试数量与总集合重叠，不相加。

最终统一结果：`complete=true`、`all_passed=true`、`source_unchanged=true`。框架 621、运行管理 103、任务服务 313、相机/技能/语音/规划等组件 627、建图纯单元 98 项通过；离线语音及故障矩阵也通过，未跳过。没有重跑 v7 的 18 包构建和八项 ROS 预览；这份新报告证明的是修改后工作区的离线验证范围。

v7 只读复核 `verified=true`，源码与安装清单没有变化，`loaded_processes_verified=false`。它不包含本次工作区补丁；不得把 v7 构建证据借给这些修改。

## 后续软件工作顺序

1. 在同一 Manager 内完成正式运行控制装配，包括 Authority、独立观测、唯一最终出口、原 Nav2 会话所有权、取消和最终交接；入口缺任一必要端口即拒绝。
2. 新图初始化补零速准备阶段；明确新建图 session 与已保存地图 bundle 的不同身份，不能为绕过就绪而虚构地图摘要。首次地图、TF 和对齐确认后再允许申请非零控制。
3. 将网页和语音确认收据、定位变更以及全部任务消费者绑定到同一上下文；保持原 request_id 幂等和未决占用。
4. 完成建图技能编排与正式 Action 接入，先保持同一授权入口，不能另起可发车 Manager。
5. 实现部署激活/回退事务，针对最终代码统一构建、隔离检查、冻结并登记实际加载版本。
6. 再连接音频/规划正式入口，并按软件完成定义交付待硬件验证清单；此后才进入静止设备和实车移动验收。

本次没有因这些缺口而直接把 legacy 改成 lease_v1 或打开 Action 运动。完整装配必须先具备，开关本身不能补齐架构。
