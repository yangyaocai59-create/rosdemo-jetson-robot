# 导航回执与目标保留复核（2026-11-10）

本次只修改工作区软件，使用真实生产回调配合假 Action Future/句柄验证。没有启动 ROS 设备、相机、导航或运动任务，没有改固件、清故障或提交 Git。

## 发现的问题

`run_object_search.py` 的原回调在读取导航接收回执后，先清除 pending Future，再判断句柄；在读取执行结果后，先清除 handle，再判断终态。

对于缺失或畸形接收回执，以及非终态执行结果，这种顺序会让后续清理失去本轮目标的追踪依据。另有部分检查使用 Python 数值相等判断，`4.0` 等会被当作合法整数状态。它们是离线审查发现的风险，不能称为已复现的硬件故障。

## 生产修改

| 输入或阶段 | 当前处理 |
| --- | --- |
| 已有 handle、pending Future 或提交结果未知 | 拒绝覆盖，不发送新目标 |
| `send_goal_async` 抛错或没有返回可用 Future | 保留提交结果未知；进入原独立暂停及清理链 |
| 接收回执为 None、accepted 缺失或非 bool | 保留原 pending Future，清理阶段再次处理；不能当作拒绝 |
| `accepted is False` | 明确拒绝，不创建活动句柄 |
| `accepted is True` | 转移到本轮 handle 后释放 pending Future |
| 结果状态为精确 int 4/5/6 | 作为本轮导航终态处理；成功条件仍仅为 4 |
| 执行结果缺失、非终态或数字/字符串伪终态 | 保留 handle，进入取消与停车检查，禁止误报成功 |
| 两帧识别触发导航取消 | 保持原规则，匹配本轮 goal UUID 的取消回执或并发已完成结果；只接受原先允许的 4/5 后继续独立停轮检查 |
| 清理中的取消接受/拒绝/超时 | 仍需本轮句柄终态；取消接受本身不证明结束 |

`nav_cancel_identity.navigation_terminal` 统一精确状态类型检查，供执行器与清理调用。`resolve_pending_navigation` 同样严格区分明确拒绝与畸形 accepted。清理异常继续记录并阻止正常交接，不自动重发、返航或清故障。

新增错误说明：`GOAL_SUBMISSION_UNCERTAIN`、`GOAL_ACCEPTANCE_INVALID`、`NAVIGATION_GOAL_UNRESOLVED`、`NAVIGATION_RESULT_INVALID`。说明仅帮助处理；停车或清理证据不确定时，仍由既有高优先级结果覆盖。

## 验证

- 新增生产 `go` 回调测试：未决目标不被覆盖、发送无 Future、缺失/畸形 accepted、明确拒绝、异常终态保留 handle、合法终态处理。
- 清理测试：畸形 accepted 不释放；浮点/字符串/布尔等伪状态不证明清理完成；异常后后续停轮收集仍执行。
- 2026-11-10 首次 camera/skills 批次：458 通过、2 失败。两个旧夹具没有定义新增使用的 pending 状态，并将 Future 模拟为字符串或直接句柄。失败报告保留：`camera_skills_20261110_navigation_review.xml`。
- 夹具改为具备 `done()` / `result()` 的假 Future，提供真实回调所需上下文；生产校验没有放宽。定向 94 项通过：`navigation_targeted_20261110.xml`。该集合与完整批次重叠，不相加。
- 最终完整范围结果见本轮实施进度和报告。

## 限制与部署

- 合法 Action 终态、四轮零速、监督器暂停及实际返航是分开的证据。本次不把取消回执或进程退出当作车轮停稳。
- 仍依赖当前 rclpy ActionClient 把 Future 绑定到原目标；没有接入独立 `NavigationGoalLedger` 候选，也没有新增跨进程运动授权。
- 保留目标不能保证故障网络或服务端一定回应；超时仍进入现有停止路径并报告未确认，不继续发新任务。
- 发布时统一更新执行器、清理辅助、回执辅助及错误说明；先正常停止旧任务和服务，核对工作区版本，再由现场安排静止/行驶回归。离线通过不能替代实际导航取消与停车验收。
