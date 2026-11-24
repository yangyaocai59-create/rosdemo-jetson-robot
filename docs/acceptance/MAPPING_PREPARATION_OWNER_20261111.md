# 新图准备进程的单一所有者与取消、清理

日期：2026-11-11。衔接 [新图初始化](MAPPING_ZERO_INITIALIZATION_20261111.md)与[零输出证据](MAPPING_ZERO_OUTPUT_EVIDENCE_20261111.md)。本批是 Runtime 接入组件，不是正式整栈切换或发车许可。

## 代码与调用关系

```text
原 LocalizationChangeCoordinator.initialize_mapping
  → 原 Runtime.prepare_mapping
    → MappingPreparationOwner.prepare
      → 受信零输出/停车采集
      → 一次 spawn_paused(session_id)
      → 有限等待 ready_probe(session_id, original_pid)
      → 再采集零输出/停车事实
      → 初始化回执（仍需地图/TF与对齐确认）
```

- 新增 `tools/runtime/mapping_preparation.py`，保存原始 Popen，不扫描进程名接管外部节点。
- `tools/runtime/manager.py` 增加显式装配、准备和取消方法；状态展示包括登记的 PID、准备状态、取消状态、故障及清理结果。状态读取不会 poll 这个单独所有者的子进程，避免抢先回收 PID。
- 复用 `tools/tasks/mapping_process.py` 的有界 SIGINT/SIGTERM 清理与组退出核对，不添加另一套按进程名杀进程逻辑。
- 现有 HTTP 路由不自动构造或启用该所有者；没有新增任意命令、任意路径或网页直启端口。

`spawn_paused` 是部署提供的“只创建进程并立即返回原句柄”的端口，不能在内部创建第二个 Manager、等待设备就绪或偷偷启动完整旧机器人栈。实际命令/安装版本仍须由正式 Runtime 装配确定；本批不把一个任意外部函数返回的 PID 当作可信来源。

## 状态与竞态处理

`EMPTY → CHECKING_ZERO → SPAWNING → WAITING_READY → PREPARED`。成功只是准备回执，不是允许行驶。

- 同一所有者只有一次准备尝试；Coordinator 负责相同 request_id 的结果查询，不能重复调用底层启动来实现幂等。
- 初始化 ticket 要求正确 operation、change_id 和正整数 epoch；启动前后核对同 boot/authority 的新鲜零输出事实。
- 创建、探测和完成后的截止时间都要检查；慢回调晚返回 true 仍失败。单调时间回退同样失败。
- 取消先登记 Event。若 spawn 正在返回途中，状态仍显示 working；迟到返回的句柄先登记，再报取消，不丢弃它。
- 准备仍工作时拒绝清理。整个 spawn 结果未知或句柄无效时，不把 `process=None` 解释成“肯定没启动”，保留占用并要求排查。
- 准备失败或取消后不自动重启，不自动释放持有资源。
- Runtime 在准备调用或未完成交接时拒绝普通模式切换，也拒绝 close 隐式遗忘这个进程。
- 发现已存在完整 legacy stack 或外部机器人进程时，在创建前拒绝，避免重复 SLAM/底盘。

Python 无法强制结束任意阻塞的受信回调；超时检查只能拒绝迟到结果，独立输出截止仍负责安全收敛。部署端口本身必须有有限 IO 等待，不能据此宣称任意 Python 阻塞已被实时打断。

## 清理顺序

1. `cancel()` 仅登记取消，不宣称已停车，也不代替 TaskManager 的运行任务取消链。
2. `close()` 先调用受信 `invalidate_context(ticket)`，必须确认原定位上下文已失效；无法确认则不停止组件、不释放占用。
3. 重新取得实际零输出、生产者静止与四轮停止事实。
4. 由原 Popen 所有者结束其进程组并核对 leader 已回收、进程组已消失。
5. 保存清理证据。只有全部确认才进入 CLOSED；清理失败保留结果、句柄和原因。

已有 READY 上下文的失效必须先撤销对应授权；如仍有运行任务或交接未完成，实际 zero_supplier 应拒绝清理。不能把本类 cancel() 接到网页“取消行驶任务”而跳过原 Manager。所有者本身不实现独立运动授权。

## 验证

- `logs/acceptance/mapping_preparation_owner_units_20261111.xml`：41通过。
- 补上上下文失效门槛后的 `mapping_preparation_owner_context_units_20261111.xml`：42通过。上述集合重叠，不相加。
- 包含一个实际无害 Python sleep 子进程，验证原始会话句柄的中断、回收及进程组消失；不调用 ROS/设备或电机。
- 原生 ROS 新图预览改为通过原 Runtime 与本所有者准备，再由安装的 Coordinator 确认。预览内假 SLAM 发布者属于测试进程，另拥有一个无害子进程；这验证接口组合，不证明已经管理实际 SLAM 进程树。
- 统一结果 `logs/acceptance/foundation_mapping_preparation_owner_20261111/report.json` 已完成：`complete/all_passed/source_unchanged=true`；框架658、运行管理155、任务313、其他组件627、建图98项通过，7包构建与9项隔离ROS检查通过。定向与统一集合重叠，不相加。
- 报告 SHA256：`c53e002c4ffc15f8db287ce0d2a0dc9d356c87d5e1084421cd5cd6b319eaa743`。此记录针对当批源码，不覆盖之后修改。

2026-11-12 后续补齐[确认阶段的进程与取消约束](MAPPING_CONFIRMATION_LIFECYCLE_20261112.md)：已准备会话的取消会使其上下文失效；原回执不能脱离所有者状态继续确认。

## 仍待完成的正式装配

1. 拆分并登记常驻底盘/雷达/最终出口与新建图 SLAM 组件，提供受控、固定版本的启动命令和实际 ready_probe。现有 full legacy stack 不能原地叠加新 mapper；新零速初始化也不能凭空取得尚未启动的底盘反馈。
2. 将真实 producer 目标账本与暂停事实、零输出采集、上下文失效回调接到同一 Runtime；禁用测试中的恒真端口。
3. 2026-11-12 已补[显式资源交接和受控替换](MAPPING_SESSION_RETIREMENT_20261112.md)，当前实例仍不自动重置。正式部署需要为每轮装配对应的新 observer/owner；更早阶段失败与重启恢复仍保留边界。
4. 接通服务端一次确认收据与 Manager 建图任务；原 `RuntimeManagedControl.prepare(map_room)` 拒绝仍保留。
5. 完整部署/回退及实际加载登记通过后，才安排新链路设备和移动验收。

本批不改默认 legacy 控制链，不删除旧版本，不提交 Git，不启动实体机器人或发送运动。
