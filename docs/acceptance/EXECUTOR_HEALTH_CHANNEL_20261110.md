# 执行器健康通道接入记录

日期：2026-11-10。对应六项基础框架 W1/W3 的后续软件批次。没有启动实体机器人栈、没有发送真实导航目标或底盘速度、没有修改固件、没有提交项目 Git。

## 已实现的调用关系

```text
原 Manager → 可选 ManagerAuthorityGuard.health_channel_factory
  → 私有 Unix SEQPACKET socketpair
  → LaunchPermit 继承一个 Manager 拥有的描述符副本
  → 登记实际 Popen/session leader → 发送上下文 bootstrap
  → 记录准备并发出原预执行许可
  → 原执行器读取 bootstrap，只上报本任务进展
```

`tools/framework/execution_health.py` 使用逐消息 `SCM_CREDENTIALS` 核对发送 UID、实际 PID 所属进程组及仍存活的原 Popen。报告绑定 task_id/context_digest/source_session，带单调生成时间、严格增长序号、阶段和布尔 ready。队列旧报告不因晚接收而变新；主进程已退出时，仍排队的报告不能续命。每次 poll 最多8条、单条最多16KB；通道不产生线程、ROS对象或设备操作。

报告仅是执行侧观测，不能代替独立雷达、轮速、定位和最终出口采集器。通道没有 reserve/activate/renew 方法；bootstrap与执行器回执不携带lease_id或Manager capability。不能仅凭`ready=true`或PID存活激活运动。

`BoundSpawnGate.spawn(..., pass_fds=...)` 只增加受限的可信继承描述符，不接受网页路径、命令或令牌。原任务命令及一次许可语义未改变。Manager在Popen后登记进程，启动失败或许可前取消会关闭自己的描述符副本；撤销仍先作用Authority，再关闭健康通道并投递原停止信号。关闭通道、收到撤销回执都不构成停轮证明。

## 执行器衔接及当前边界

默认server仍没有配置该factory，保持现有支持链。只有可信运行代码建立并继承socket时，寻物执行器才启用健康接口；人工设置环境变量本身不能创建有效通道。

受管新入口会先完成原静止/定位检查，再上报READY_PAUSED并等待Manager的独立ACTIVE回执。父端只能用匹配的真实Authority ACTIVE快照发送回执；不发送lease秘密。回执核对世代、boot、fence、上下文和期限，不能替代最终Gate检查。执行器收到后仍按原门控等待启用，并在ARMING期间核对新鲜定位、监督器和四轮静止；之后才进入原任务流程。

启用新通道的执行器拒绝旧的`scan_cmd_vel_guard → /cmd_vel`路径，要求新的最终出口。**当前新的真实最终出口和默认runtime采集器尚未装配，因此这不是可直接开车的配置。** 不要只注入factory或手动发ACTIVE来“解锁”。默认无通道路径、0.15m/s与0.40rad/s上限、两帧0.35识别与照片规则没有改变。

后续还需把初始化期间的有界预约保活、活动期独立健康监督、观察/拍照阶段的显式零速保持和导航来源交接一起装配。缺少这些时旧租约会保守过期；不能通过放宽TTL或伪造原始速度新鲜度掩盖。

## 验证及记录

- `next_six_execution_health_20261110_corrected.xml`：34项，真实无害子进程及Unix凭据、来源时间、重放、父子FD传递、取消前副本关闭。
- `next_six_execution_health_20261110_bound.xml`：40项，增加ACTIVE前不放行、回执不泄露租约秘密、同一回执不重复消费。
- `next_six_health_lifecycle_20261110/report.json`：框架502、运行管理32、任务服务296项通过，源码清单前后相同。
- `next_six_health_camera_skills_20261110.xml`：原522项中的508通过，14项AST提取夹具缺少新注入依赖而失败，失败记录保留。
- `next_six_health_camera_fixtures_20261110_corrected.xml`：更新提取夹具并增加新模式拒绝旧出口检查，86项通过；覆盖前述14个失败节点。其余未改变的508项未重复运行，不把定向复测描述成再次全量验收。

这些集合有重叠，不相加。所有子进程均为临时Python/bash测试程序；没有打开串口、麦克风或相机。此前完整ROS隔离验证、17包安装树和948文件源码快照属于上一个软件检查点，不能将其哈希静默改为本批新源码。最新组合证据见健康批次delivery summary。

## 后续版本2与具体运行端口

受控 `ManagedTaskControl` 现要求明确协商的健康报告版本2，附原生产导航台账；取消回执不代替目标终态。新增 `RuntimeManagedControl` 与独立观测/四轮/来源联合检查。默认 server 仍未启用；上文“尚未装配”描述的是当时默认生产状态，不能据此否定新增的显式端口，也不能把端口测试描述为默认实车链部署。详见 [运行控制与冻结构建](RUNTIME_CONTROL_AND_FROZEN_BUILD_20261110.md)。
