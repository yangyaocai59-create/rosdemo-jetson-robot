# 任务级建图执行器与原 Manager 启动边界

日期：2026-11-13。范围：工作区软件、实际父子进程和隔离 ROS；没有启动实体设备、发车、清故障、修改固件、激活部署或提交 Git。

## 本轮交付

1. 新增安装入口 `room_mapper_managed`，同一进程复用原 `RoomMapper`。入口不调用 `room_mapping.sh`、launch 或第二套 SLAM/底盘/Nav2；只允许原父进程继承的健康通道和版本 2 目标账本。
2. 父进程 bootstrap 可携带 `prepared_mapping` 会话绑定：固定绝对目录、`session.json` SHA256、原准备会话 ID。子进程先核对摘要，再核对四个会话配置文件；必须是新图、暂停、真实输出配置。恢复旧图、自动开始、预览配置、批准后修改文件均拒绝。摘要是可信本机流程的内容绑定，不是签名，也不证明 SLAM 活着。
3. 会话创建独占的 `managed_execution.json`，失败也保留，不重用同一会话重试。记录任务、上下文、来源和原子进程 PID；不保存租约秘密。
4. 管理器实际 ACTIVE 确认之前，任务不调用监督器 enable。公开 start/return 服务不能绕过该路径；内部 `begin_start` 和 `request_enable(True)` 也检查激活状态。暂停、结束和取消仍可使任务进入退出流程。
5. 健康报告由原单线程执行路径产生，不用独立线程掩盖主执行器阻塞。未变化状态限频到 20 Hz，状态/账本变化立即报告；继承通道断开或阻塞导致退出，不能自行延长父租约。
6. 复用上一批 `QUIESCING → HOLD → NAV` 规则，中途保存/返航与最终退出区分。开始前、等待 ACK 时、收到 ACK 后均重新检查实际就绪；最终退出撤销本地 enable 能力并尝试暂停、取消、回收全部自有资源。
7. 原 `Manager` 支持可信 guard 提供的任务级执行入口，仍经过原 LaunchPermit、进程登记、持久化和一次性许可。必须与 Manager 本轮输出目录一致、有继承通道、使用预执行屏障且为 map_room；不匹配就拒绝，不能回退到 legacy 整栈启动。
8. 新旧建图入口共用 `framework.mapping_result` 的结果与进度转换。托管任务保留原始 `mapping_result.json`，退出清理后写 `result.json`；不自行伪造“本进程组已消失”。实际进程回收和独立停车交接仍由父所有者核验。

## 主要代码

| 路径 | 责任 |
|---|---|
| `src/rosdemo_auto_mapping/rosdemo_auto_mapping/managed_executor.py` | 读取绑定会话、独占任务声明、真实 ACK 等待、单线程健康、清理及结果封装 |
| `.../node.py` | 复用原建图算法；托管模式关闭公开启动旁路，原始结果单独保留 |
| `.../navigation_identity.py`、`setup.py` | 安装相同的规范 SDK，拒绝缓存导入混装，安装 task-only 入口 |
| `tools/framework/execution_health.py`、`mapping_execution.py` | 继承 socket bootstrap 的可选准备绑定；未改变原健康报告身份和新鲜度要求 |
| `tools/tasks/managed_task_control.py` | 原 guard 的可信 `execution_launch_supplier` 和绑定查询，不建立另一个 Manager |
| `tools/tasks/task_manager.py`、`tools/framework/bound_spawn_gate_candidate.py` | 固定 native 命令，经原启动许可，不接受网页任意 argv |
| `tools/framework/mapping_result.py`、`tools/tasks/mapping_adapter.py` | 共用状态及结果投影，legacy 路径继续复用原进程清理 |

可信 `execution_launch_supplier(receipt)` 返回：

```json
{
  "executable": "/固定安装前缀/rosdemo_auto_mapping/lib/rosdemo_auto_mapping/room_mapper_managed",
  "execution_artifact": {
    "kind": "prepared_mapping",
    "session_directory": "/原Manager本轮directory",
    "session_sha256": "64位小写SHA256",
    "mapping_session_id": "原Runtime准备回执的session_id"
  }
}
```

这不是 HTTP 参数或可由前端声称的就绪证据。部署适配必须核对原 Runtime 准备所有者、当前定位世代、实际 SLAM/Nav2 配置、安装产物和存活状态，再提供该结构。子进程只核对其文件和通道，不接管这些上层责任。

## 已做验证与失败保留

- `mapping_executor_bootstrap_20261113.xml`：35 项通过，继承绑定与原健康协议兼容。
- `mapping_executor_lifecycle_20261113.xml`：54 项通过，会话、安装导入、启动旁路与生命周期。
- `mapping_executor_actual_ack_20261113.xml`：28 项通过，真实父子 socket、真实 Authority ACK；子进程只有无害标记，不发送 ROS 目标。
- `managed_mapping_results_20261113.xml`：36 项通过，原始证据与 Manager 结果分离、清理和原导航测试。
- `managed_mapping_manager_routing_fixed_20261113.xml`：31 项通过，原 Manager 配合无害 native 测试入口；确认没有执行 legacy launcher，目录/任务/屏障不匹配时不创建任务子进程。
- 首轮 `foundation_managed_mapping_20261113/report.json` **保留为失败**：组件集合 626 通过、1 失败，原因是模拟安装夹具漏列新增 SDK 且仍要求 9 项预览；已同步到 10 项，3 项定向检查通过。该首轮实际 7 包构建、安装 SDK 比对和 10 项隔离 ROS 都通过，不覆盖其总报告 false。
- 首轮 `managed_mapping_manager_routing_20261113.xml` **保留为失败**：测试错误地在 Manager 已释放准备槽后读取 `preparation_gate`。改为保存实际 factory 构造的原 gate；未修改生产行为来迁就测试，复测为上述 31 项通过。

实际安装入口的隔离检查在 localhost/domain 148：只看到 `room_mapper` 和检查节点；`/cmd_vel` 发布者为 0，没有发送 ACTIVE；公开 start/return 拒绝；断开父 socket 后子进程以失败状态自行退出，未靠测试信号促成退出，原进程组清理确认。它验证真实入口，**不证明设备就绪、完整建图任务或车轮停车**。

最终统一报告：`logs/acceptance/foundation_managed_mapping_final_20261113/report.json`。

- `complete=true`、`all_passed=true`、`source_unchanged=true`。
- 框架 709、Runtime 230、任务服务 320、其他组件 627、建图 149 项全部通过，均无跳过/错误/失败；这些集合与上面的定向集合重叠，不累加。
- 离线语音、故障矩阵、7 包构建、规范 SDK 安装逐字节比对、10 项隔离 ROS 检查全部通过。
- 报告 SHA256：`70a6084f6f299c85d0041cb3cc1b695cc7e1cda9a46331bd473c55b18afb50f6`。
- 实际安装子进程断开父通道后的 `result.json` 为 `saved=false / returned=false / stopped_verified=false`，保留 `Broken pipe` 与交接未确认；没有因为进程组最终回收就改写为停车成功。
- `git diff --check` 通过。最终回归后仅更新本验收文档与进度索引，未再修改代码。

## 仍未完成的生产装配

不能把本轮写成 W1—W6 全部交付，也不要给用户 `room_mapper_managed --real` 之类的发车命令。

1. `RuntimeManagedControl.prepare()` 仍拒绝默认 map_room；没有真实 Runtime/上下文/SLAM/Nav2 所有者提供上述可信绑定时，保留拒绝是正确行为。原 `server.py` 也尚未装配完整 execution_guard。
2. 持久底盘/雷达/最终速度出口与每会话 SLAM/Nav2/RoomMapper 的生命周期拆分、原进程回收和上下文交接仍需完成；不能简单用两个完整 bringup 拼起来。
3. 新入口的实际确认后完整探索、checkpoint、返航和独立清理闭环，仍需在最终装配版本上验证。目前实际安装入口检查只覆盖不激活和父连接丢失，激活测试使用无害进程。
4. 本轮尚未生成并激活新的 18 包冻结发布；旧 v7 冻结安装未改动。实际加载版本、部署切换和回退交接仍待完成。
5. 实体寻物/建图回归与扬声器实物、回声测试继续留在完整软件装配之后。

下一步应完成第 1、2 项的真实所有者装配，再做一次对应的整链隔离验证；不能通过删掉 mapping 拒绝条件或给接口填固定 true 来替代。
