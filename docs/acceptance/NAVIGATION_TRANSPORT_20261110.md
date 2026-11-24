# 导航身份边界生产接入（2026-11-10）

## 接入结果

生产 `run_object_search.py` 中的原 ActionClient 由 `tools/skills/navigation_transport.py` 包裹。目标发送仍由原执行器负责，没有新增服务器、速度发布者、线程或独立任务入口。`NavigationGoalLedger` 已成为生产依赖，旧文档中的“导航账本尚未接入”应以本记录为准。

```text
SearchMission → SearchSkills → go（原门控、观察中断、返航与停轮）
  → NavigationTransport
    → 生成实际 ROS UUID → 登记 task/invocation/UUID → 原 ActionClient
    → 接收回执核对 → OwnedHandle
    → 匹配本轮的取消请求/应答 → 本轮执行结果
  → 原四轮停止、定位误差、监督器暂停与最终清理
```

## 身份、状态与失败

- 每个目标在调用 `send_goal_async` 之前登记本轮 task_id、递增调用编号和真正传给 rclpy 的 goal_uuid；不根据目标位置猜测身份。
- 接收回执必须有精确 bool accepted 和相同 UUID。缺失、畸形或异目标回执不作为拒绝，也不允许下一目标覆盖未决提交。
- 映射 Future 保留原 executor Future；只有调用方消费合法结果才更新对应状态。回调接收映射后的 Future；重复读取幂等，未完成 Future 不会被当作空回执。
- 导航句柄访问核对 UUID 与当前调用。旧句柄或迟到结果不能改写新目标。取消应答必须匹配实际 UUID；取消被接受不等于目标终态。
- 精确 int 4/5/6 才是导航终态。4 在取消之后到达仍仅是导航结果，不代表任务成功或允许交接。现有执行器的候选停止、返航容差及独立门控条件不变。
- 发送异常、结果未知和原句柄未结束时，账本阻止新发送；不会自动重试或改目标。`destroy()` 仅释放原客户端资源，不会把活动目标标成终态或停稳；关闭后拒绝新发送。
- 账本每任务最多4096个不同UUID；错误摘要最多16条。`navigation_identity` 保存当前导航记录和调用数量，不是全量历史数据库。源任务ID长度沿用账本128字符上限，标准调度ID为32字符。

## 结果与控制权

新增 `result.json.navigation_identity`：scope、goal_count、current（task/invocation/UUID、接收、取消与终态）、errors。`stopped_verified` 仍为未知；导航账本从不填写车轮停止或控制权释放。原有 `navigation_result`（导航失败）、wheel_stop_evidence、supervisor_pause_evidence、returned、cleanup_errors 均保留。

该字段只来自本次受信执行器。它不是独立运动凭证，不证明跨进程归属或全局ROS发布者受到仲裁。旧图像、历史瓶子位置、旧任务坐标均不会因接入账本而获得新用途。两帧、0.35、普通拍照不要求居中/深度/地图坐标的策略保持不变。

## 离线证据

- 单元/生产回调定向批次：`navigation_identity_20261110_initial.xml`、`navigation_identity_20261110_hardened.xml`，覆盖错误UUID、迟到结果、未决提交、取消接受与终态分离及原清理兼容。
- `navigation_real_types_20261110.xml`：本机实际 rclpy Future、ClientGoalHandle、UUID、Nav2及CancelGoal消息类型2项通过。未调用 rclpy.init、未创建节点/发布者/设备；这不是ROS网络或实车测试。
- 完整相机/技能最终批次见 `camera_skills_20261110_lifecycle_closeout.xml`；上述定向集合不重复计数。

## 部署与限制

正常停止旧任务和服务后，统一更新执行器、navigation_transport、navigation_goal及错误说明；新依赖不能只复制单个脚本。保留源码指纹与运行证据，部署后先静止核对定位、实际加载版本与输入，再单独安排导航/取消/寻物返航回归。此轮没有自动部署、启动设备、移动车辆、烧录或提交Git。

本次保持单进程同步技能边界；未开启独立Action运动能力、跨进程运动租约或全局速度仲裁。实际服务端失联仍可能无法确认终态，须按原停止与保留所有权规则处理，不能删除账本或清故障绕过。
