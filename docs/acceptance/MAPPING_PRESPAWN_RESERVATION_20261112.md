# 新图准备：启动前登记与失败后的明确结束

日期：2026-11-12。延续[会话结束与交接](MAPPING_SESSION_RETIREMENT_20261112.md)，只做软件和隔离验证。

## 修改原因

原流程先检查零输出/停车，再调用 Runtime 启动准备。如果检查提前失败，协调器已持有定位 ticket，Runtime 却还没有登记该 ticket；不能凭空宣称没有创建子进程，也无法走原所有者的结束流程。

## 当前顺序

```text
检查新所有者为 EMPTY
→ 创建并撤销旧定位世代，取得本次 ticket
→ Runtime.reserve_mapping(ticket)：登记 RESERVED，会话ID生成，无进程副作用
→ 等待并检查输入、零输出与四轮停止
→ Runtime.prepare_mapping(ticket)：RESERVED → CHECKING_ZERO → SPAWNING → PREPARED
→ 原生地图/TF核对及对齐确认
→ 原所有者清理、精确结束上下文、持久记录交接
```

`reserve()` 对同一 RESERVED ticket 幂等，不重置取消状态，不允许换 ticket。`prepare()` 复用原登记会话，不能把新实例或新 session 偷换到中间。所有者状态查询现在包括 `boot_id` 与完整 `ticket`。

协调器新图依赖是五个必需的受信端口：`prepare_mapping`、`observe_mapping`、`mapping_confirmation`、`mapping_admission`、`reserve_mapping`；没有恒真默认端口。`finish_mapping` 作为明确结束端口装配，未装配时拒绝结束操作。旧定位模式不需要这些端口。

## 提前失败的处理

- 输入超时、畸形事实、取消或协调器关闭时，保留原 RESERVED 会话和 ticket；不自动重启。
- 通用 `Runtime.cancel_startup()` 也识别 RESERVED 阶段，即使 Runtime 还没有进入进程启动调用也会登记取消；输入采集晚返回不能因此继续创建进程。
- 明确结束时，仍先失效上下文并撤销原授权，再采集**当前**零输出及停车事实。以前输入失败不构成现在可清理的许可。
- 确认从未尝试 spawn 的原所有者，可以产生 `created=false` 的原始清理事实。该事实仍经过 Runtime 落盘与上下文结束检查。
- 若已经尝试创建进程但调用抛出、未返回有效句柄，保持 `SPAWN_UNCERTAIN`，绝不退回“未创建子进程”分支。
- 若已有成功启动回执，结束证据必须承认创建过子进程；不能用 `created=false` 绕过 leader/进程组核对。
- 旧请求结束后，保留 `pre_retirement_state`、`pre_retirement_reason_code`、`retirement_attempts` 和第一次结束失败原因。RETIRED 表示资源交接成功，不表示原任务运行成功。

上下文 ticket 尚未返回的撤销失败、并发登记身份冲突等不自动恢复。跨服务重启后的记录读取也只用于排查，不据此启动车辆。

## 验证证据

- `logs/acceptance/mapping_reservation_units_20261112.xml`：88项定向测试通过，包含前批结束/取消/确认集合，不与旧报告相加。
- 原生 ROS 新图预览新增：先注入零输出事实失败，验证未创建观察器或子进程；按原身份结束、保存 `created=false` 记录；再换入新所有者，完成实际安装协调器的假地图/TF确认与进程清理。
- 统一报告 `logs/acceptance/foundation_mapping_reservation_20261112/report.json` 已完成：`complete/all_passed/source_unchanged=true`；框架658、运行管理193、任务313、组件627、建图98项通过，7包构建、9项隔离ROS预览及离线语音、故障矩阵通过。SHA256：`98c27fef0846dfe2be1a3b3e77974b8dcb1e60626808d2c071861d0cc579832d`。
- 原生预览确认启动前失败回执 `created=false`，原会话结束后显式替换所有者成功，实际 `/cmd_vel` 发布者为0；上下文在进程清理前失效，执行器已清理。
- 统一检查后仅补通用取消入口对 RESERVED 阶段的处理及对应测试。`mapping_reserved_cancel_20261112.xml`：全部运行管理及新图初始化定向集合226项通过，无失败/跳过。配套 `.json` 记录两处后续源码变化、基线报告和 JUnit 摘要。其余源码与统一报告一致；不重复全套检查或叠加重叠测试数量。

仍待正式完成：实际固定版本的底盘/雷达/最终出口与SLAM组件装配，生产者账本和服务端确认收据接入 Manager，完整发布激活/回退。默认实体控制链未切换，没有启动设备或运动，没有 Git 提交。
