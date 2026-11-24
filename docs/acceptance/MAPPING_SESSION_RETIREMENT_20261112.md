# 新图会话清理、上下文结束与下一轮交接

日期：2026-11-12。衔接 [确认生命周期](MAPPING_CONFIRMATION_LIFECYCLE_20261112.md)，对应 W1/W2/W4。

本批补齐原 Runtime 与原定位协调器的会话结束流程，允许受控地连续初始化两轮新地图。它不是正式网页建图入口迁移，也不是设备或运动验收。

## 原有缺口

1. 原进程所有者只能挂载一次。即使已经 CLOSED，也没有受控替换接口。
2. 取消会让定位上下文进入 FAULT，但 pending ticket 和协调器 active 请求没有完整的结束路径。
3. 如果只按进程退出判断结束，可能在撤销失败、组退出不确定、证据尚未保存时开始下一轮。
4. 如果过早创建下一定位世代，然后才发现新的所有者还未装配，会留下不能正常启动的未完成变更。

## 实现调用链

```text
LocalizationChangeCoordinator.retire_mapping(request_id, change_id)
  → 原 Runtime.finish_mapping(ticket, commit)
    → 原 MappingPreparationOwner.close()
      → 精确失效旧上下文并撤销对应授权
      → 新鲜零输出、生产者静止和轮速停车证据
      → 结束原 Popen 子进程组，核对清理
    → 持久保存 CLEANED 回执
    → commit：原 ContextAuthority.retire_mapping(ticket, receipt)
    → 持久保存 RETIRED 回执及上下文结果
    → Runtime 登记允许交接
  → 协调器将旧请求标成 RETIRED，清除 active
```

上下文结束后保持 INVALID，不会恢复旧 READY，不会授予运动权限。只有部署代码显式调用 `Runtime.replace_mapping_preparation(new_owner, previous_ticket=...)`，才能换入同一 boot 下尚未使用、未取消的新所有者。

## 接口与架构要求

- 原 `LocalizationChangeCoordinator` 新增 `mapping_admission`、`finish_mapping` 受信装配端口和 `retire_mapping` 方法；不新增第二个调度器、不开放 HTTP 任意清理接口。
- `mapping_admission()` 在创建上下文变更前检查新所有者为 EMPTY、没有取消、没有模式转换。没有装配新所有者时直接拒绝，不消耗 request_id、不改变当前定位世代。
- 随后补齐 `reserve_mapping(ticket)`：取得上下文 ticket 后、等待输入证据前，登记原所有者的 RESERVED 会话，不启动设备。这样输入检查失败后仍能按原身份证明未创建子进程；详见[准备登记补齐](MAPPING_PRESPAWN_RESERVATION_20261112.md)。
- 完成准备后，任何新定位操作必须等旧 mapping 请求 RETIRED。旧 request_id 重试仍返回旧记录，不重启进程，也不清理新会话。
- `Runtime.finish_mapping()` 持有转换占用，但慢清理和写盘不持有 Runtime 状态锁。状态查询可继续；准备、替换和模式切换被拒绝。
- 清理回执绑定 boot_id、完整 ticket、session_id、CLOSED 状态和原进程清理结果。schema 和 epoch 必须是真正整数；存在启动回执时，不允许伪称没有创建子进程。
- `ContextAuthority.retire_mapping()` 只处理原 mapping ticket 和世代；须已成功失效，核对清理身份后才能清除 pending。与失效回调共用同步锁，避免撤销尚未完成就结束上下文。
- Runtime 在清理前不会丢弃原句柄。只有 CLEANED 回执写盘、上下文结束、RETIRED 回执写盘都成功，才登记允许替换。
- 新所有者必须与旧所有者是不同实例、同 boot、EMPTY、无 ticket、未取消。不能重用一个旧实例来“清空状态”。

装配示意（依赖均由正式部署提供，非独立运行命令）：

```python
runtime.attach_mapping_preparation(owner)
coordinator = LocalizationChangeCoordinator(
    context, mode='mapping',
    stop_evidence=trusted_zero, apply_native=trusted_native,
    prepare_mapping=runtime.prepare_mapping,
    observe_mapping=observer.observe,
    mapping_confirmation=runtime.mapping_confirmation,
    mapping_admission=runtime.mapping_admission,
    reserve_mapping=runtime.reserve_mapping,
    finish_mapping=runtime.finish_mapping,
)
# 结束当前受控会话，调用前由任务层完成目标取消及停车交接。
result = coordinator.retire_mapping(request_id, change_id)
# 明确取得 RETIRED 结果后，再装配下一轮所需的新 observer/owner。
runtime.replace_mapping_preparation(new_owner, previous_ticket=ticket)
```

`trusted_zero`、原生观察和进程启动必须是真实受控来源。单元测试里的假端口不能接到实体车。

## 失败和幂等语义

| 情况 | 行为 |
| --- | --- |
| 撤销、零速或进程组清理失败 | 保留原所有者与未完成 ticket；不产生可交接状态 |
| CLEANED 写盘失败 | 原进程可以已退出，但上下文不结束；明确重试同一结束请求 |
| 上下文结束后 RETIRED 写盘失败 | 不允许替换；重试使用同一清理回执，幂等结束上下文后再次写盘 |
| 正在结束时重复请求 | 返回 BUSY；状态查询不被慢清理锁住 |
| 已结束的请求重试 | 返回旧 RETIRED 结果；没有再次启动、再次停止或操作新会话 |
| 旧 ticket 请求替换当前所有者 | 拒绝，不影响新会话 |
| 协调器已关闭 | 禁止新工作，仍允许按原身份完成清理 |

回执写入 Runtime 状态目录的 `mapping_retirement_<boot及ticket摘要>.json`，不同会话使用不同文件。写入复用 fsync + 原子替换；错误向上传递，不静默释放占用。该文件仅是清理/交接证据，不是重启后重新授予控制权的许可。

## 验证

- `mapping_retirement_units_20261112.xml`：77项定向检查通过；补齐开始前检查后 `mapping_retirement_admission_units_20261112.xml`：78项通过。两者重叠，不相加；之后的严格清理回执检查由统一报告覆盖。
- 新增 `tools/runtime/tests/test_mapping_retirement.py`，覆盖连续两轮、旧请求重放、原上下文过期、两处写盘失败、清理不确定、替换身份错误、并发结束、关闭后清理、撤销失败后重试。
- 原生 ROS 预览使用实际安装的协调器、原 Runtime、无害子进程和假地图/TF；补查 RETIRED 回执和旧请求重放不启动新进程。不存在实体 `/cmd_vel` 发布者。
- 该批统一报告 `logs/acceptance/foundation_mapping_retirement_20261112/report.json`：`complete/all_passed/source_unchanged=true`；框架658、运行管理186、任务313、组件627、建图98项通过；7包构建和9项隔离ROS检查通过。SHA256：`dca4db45f5d8430eb8edbc3387ec9bc9077eb72ad7cc322bd82ee07147608a2d`。后续准备登记改动由独立新报告验证，不冒用此结果。

## 下一步与边界

仍需正式拆分常驻底盘/雷达/最终出口和新 SLAM 组件，接入固定安装版本、真实生产者目标账本、网页确认收据和 Manager 建图流程，以及完整发布激活/回退。

本次结束流程要求原 Runtime 已登记该 ticket。随后已用 RESERVED 阶段覆盖输入检查之前的所有权登记；若连上下文 ticket 都未能取得（例如原授权撤销失败），或所有权登记本身冲突，仍不制造“未启动且已清理”的回执。重启后的回执读取/人工恢复也不自动恢复运动权限。

新链路仍未替换正式控制入口，不能用本批隔离检查宣称 W1—W6 已完成或进入新版移动验收。没有启动实体设备、修改固件或提交 Git。
