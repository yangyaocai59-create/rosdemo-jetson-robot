# Runtime 建图会话绑定与导航候选输出拆分

日期：2026-11-14。对应 W1/W2/W3/W5；软件续作，不是实车验收或整版交付声明。

## 本轮完成

1. 原 `Runtime` 保存安装版 SLAM 组件与原 `MappingPreparationOwner` 的对应关系。替换所有者时同步替换或清空组件，不借用上一轮安装组件的记录。
2. 新增 `Runtime.mapping_task_evidence(directory, localization=..., context_id=...)`，把任务文件与当前实际持有的 SLAM 进程、已确认的定位会话相互核对。只读验证，不创建任务、启动节点或申请运动授权。
3. `InstalledMappingComponent.task_session_evidence()` 复用任务执行器的严格会话校验，核对实际安装版 SLAM 的有效参数和安装清单中的 `room_mapper_managed`。输出 Nav2 配置摘要，明确标记导航尚未验证加载。
4. 原 `navigation.launch.py` 增加 `lease_source_v1` 候选模式，只保留 Nav2、碰撞监控、平滑器、雷达速度保护和启动检查；最终速度出口由将来的独立持久所有者管理。该模式只接受 `enable_motion=false`，输出固定为 `/navigation/cmd_vel_scan_guarded`，不会创建最终 `/cmd_vel` 出口。
5. 原 `legacy` 和组合候选 `lease_v1` 的路由保持原行为。正式 bringup/server 没有切换到新模式，`RuntimeManagedControl` 的建图受理拒绝仍保留。

## 发现的接线缺口与处理

上一轮已实现任务级建图执行器、会话摘要、激活确认及 Manager 内部启动路由。但“文件正确”不足以证明文件属于 Runtime 当前持有的 SLAM 会话；也不能仅凭缓存状态认为原进程仍活着。

现在检查以下事实：

- 原 Runtime 当前持有的是同一个组件和所有者，组件的启动/回收方法确实属于该所有者。
- 所有者仍为 PREPARED，未请求取消；通过原所有者检查原 `Popen`，不以相同 PID 替代同一进程句柄。
- 使用原 `LocalizationContextAuthority.require()` 获取 READY 上下文；必须是 schema 2 的 live mapping session，且 boot、session、定位 epoch 与原所有者一致。
- 会话必须为 fresh、paused、real-output，没有旧图恢复、自动启动或旧起点继承；仍复用原严格文件清单与摘要验证。
- 任务的 `mapper.yaml` 必须与安装组件实际有效参数一致；任务执行入口必须在同一安装清单内且未被修改。

磁盘/安装清单核对可能耗时，放在生命周期锁之外。完成后再次检查原所有者、原句柄和 READY 上下文。检查期间发生取消、清理、子进程退出、重定位或发布端变化，就拒绝返回旧证据。

建图时正常的 `map_revision` 更新允许发生；它不等于更换定位世代。当前起点、发布端及其他上下文字段不能随之悄悄替换。

## 代码入口与返回含义

| 入口 | 职责 |
|---|---|
| `tools/runtime/manager.py` | 组件/原所有者对应关系，定位及生命周期前后复核 |
| `tools/runtime/mapping_component.py` | 安装清单、任务文件及实际 mapper 参数一致性 |
| `src/rosdemo_motion_guard/rosdemo_motion_guard/routing.py` | 候选 Nav2 固定输出路由，无最终出口权限 |
| `src/rosdemo_navigation/launch/navigation.launch.py` | 复用原导航组件和保护节点，支持只输出候选速度的模式 |
| `tools/runtime/tests/test_mapping_task_binding.py` | 原 Runtime、原定位协调器和假进程的绑定/竞态检查 |
| `src/rosdemo_navigation/test/test_source_launch.py` | 构造实际 launch 描述但禁止执行任何节点，检查新旧路由 |

`mapping_task_evidence()` 返回：

- 原 SLAM 进程登记 ID、当前定位上下文。
- `execution_artifact`：任务目录、session.json 摘要、当前 mapping session ID。
- `task_executable`：安装入口及安装树摘要；`process_loaded_verified=false`。
- `mapper_effective_parameters_sha256`：通过核对的 SLAM 有效参数摘要。
- `navigation_parameters_sha256`：任务 Nav2 配置文件的字节摘要。
- **`navigation_loaded_verified=false`、`motion_authorized=false`**。

这份返回值是可信装配过程的一个输入，不是完整 `executor_launch` 回执。不能直接把它接到网页发车按钮或用它替代独立停车、Nav2 原进程、控制源和最终出口检查。返回后的健康状态仍需持续监督。

安装清单证明所检查的磁盘内容；不证明正在运行的进程已加载这些字节，也不防御具有同等文件写权限的恶意进程。正式版本冻结/加载登记仍是后续工作。

## 验证结果

最终统一记录：

`logs/acceptance/foundation_runtime_mapping_binding_20261114/report.json`

- `complete=true`、`all_passed=true`、`source_unchanged=true`。
- 框架 716、Runtime 254、任务服务 320、其他组件 627、建图及导航启动描述 155 项通过，无跳过。
- 离线语音、故障矩阵、7 包构建、安装核心文件比对和 10 项隔离 ROS 检查均通过。
- 新增导航启动模式通过描述级检查；本轮没有真实启动整套 Nav2 来验证它的运行生命周期。10 项隔离 ROS 检查的具体范围以各自报告为准。
- 报告 SHA256：`6c51fb65146d04626ad2fad60e7c8230d6805a2a2745ef6d04a162bbdce667e1`。

定向记录：

- `mapping_task_binding_20261114.xml`：115 通过、1 失败。失败在测试夹具尝试修改只读测试可执行文件时遇到 PermissionError，尚未进入产品校验代码；没有覆盖原记录。
- `mapping_task_binding_fixed_20261114.xml`：修正测试夹具权限后，绑定/生命周期/路由检查合计 147 项通过。
- `navigation_source_launch_20261114.xml`：6 项通过。

定向集合和统一集合有重叠，数量不相加。统一验证结束后仅更新文档。未修改旧冻结发布、未提交 Git，未启动实体设备或发送运动指令。

## 剩余软件工作（不能标为已完成）

1. **Nav2 原会话所有者**：使用新候选输出模式，绑定本轮 Nav2 原进程、实际加载配置、发布端及退出/清理事实；不能仅比对本轮返回的文件摘要。
2. **持久设备与最终出口**：将底盘、雷达、里程计和唯一最终输出的生命周期，与可替换的 SLAM/Nav2 会话彻底分开；模式切换仍需原所有者交接。
3. **正式 server/Manager 接线**：在原唯一 Manager 上装配控制 guard、定位确认、任务配置、执行器与取消；保留准备失败时不回退到 legacy 整栈启动的规则。
4. **完整结束与下一轮**：任务实际目标账本、停车、任务进程组、Nav2、SLAM 和定位世代结束串成一个可复查的事务；失败保留占用和证据。
5. **统一部署**：新冻结安装、加载证明、激活/回退和正式 Action/语音确认贯通。当前 `activate` 拒绝和 Action 默认禁止运动的行为不变。

W1—W6 仍未整体交付。本轮没有新增实车操作命令，不能拿候选模式代替已经验收的旧入口直接发车。
