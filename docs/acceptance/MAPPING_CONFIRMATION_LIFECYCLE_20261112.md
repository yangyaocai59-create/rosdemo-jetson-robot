# 新图确认与原进程生命周期绑定

日期：2026-11-12。对应 W1/W2/W4。仅修改和验证软件，不启动实体设备或发送运动，不提交 Git。

## 发现的问题

原实现保留了启动句柄和取消状态，但 `confirm_mapping()` 只核对地图、TF、零输出及启动回执。准备成功以后原进程退出或被取消，仍可能利用尚新鲜的地图数据确认上下文。清理会失效上下文，单独取消准备则没有这一步。

## 修改与接口

- `MappingPreparationOwner.confirmation(startup)` 是受信的上下文管理器。必须为 PREPARED、没有取消登记、回执精确匹配、原 Popen 仍存活、单调时间未回退，才允许进行短暂的内存上下文提交。
- `Runtime.mapping_confirmation()` 只委托当前登记的所有者。装配所有者和模式转换共用 `startup_guard`，防止附加过程与准备并发。
- `Runtime.cancel_startup()` 在切换锁内取得原所有者，释放该锁后再请求取消/上下文失效；慢撤销回调不会阻塞准备流程的 finally 收尾。
- `LocalizationChangeCoordinator` 的新图装配要求三个端口齐全：准备、原生观察、所有者确认。没有默认恒真回退。先在锁外采集 ROS 观察，再进入所有者确认范围；在范围内重读关闭状态和当前时间，避免等待锁之后仍用旧时间校验新鲜度。
- `cancel()` 先登记取消 Event，再与短暂确认提交同步。已经产生准备回执的会话，必须完成对应上下文失效才返回；失效失败保持 FAULT 和原始句柄。不能把取消返回解释为物理停轮。
- `LocalizationContextAuthority.invalidate_mapping(ticket)` 精确绑定原 change_id/epoch，不允许旧所有者失效新一轮上下文。READY 状态也可以失效；先将状态变为 FAULT，再撤销对应授权。重复取消/清理仍可调用；撤销失败保留故障。
- 原生 ROS 预览使用真实安装的协调器、原 Runtime、无害子进程句柄和假 SLAM 发布者，补查取消 READY 后旧 context_id 不再可用。

```python
owner = MappingPreparationOwner(
    boot_id=context.boot_id,
    spawn_paused=trusted_spawn,
    ready_probe=trusted_probe,
    zero_supplier=trusted_zero,
    invalidate_context=context.invalidate_mapping,
)
runtime.attach_mapping_preparation(owner)
coordinator = LocalizationChangeCoordinator(
    context, mode='mapping', stop_evidence=trusted_zero,
    apply_native=trusted_native,
    prepare_mapping=runtime.prepare_mapping,
    observe_mapping=observer.observe,
    mapping_confirmation=runtime.mapping_confirmation,
)
```

以上是依赖装配示例，不是可执行的发车脚本。`trusted_*` 必须由正式部署提供实际来源证据，不能使用测试中的恒真回调。

## 并发约束

1. ROS 采集不持有所有者确认锁，采集阻塞期间仍可取消。
2. 确认范围内仅允许短暂的上下文验证/内存提交，不允许网络请求、等待设备或重新获取 Runtime 锁。
3. 若取消与提交同时发生，取消 Event 立即登记；取消返回前对应上下文必须失效。协调器历史 READY 回执不是当前授权，消费者必须向上下文 Authority 核验 context_id。
4. 原进程存活检查只是确认瞬间的事实，不能代替持续图来源检查、独立最终出口与进程监督。正式运行链仍须整套接通。
5. 清理依然要求新鲜零输出、生产者静止、四轮停止、leader 回收和进程组消失；本批没有放宽这些条件。

## 验证记录

- 定向集合 `logs/acceptance/mapping_confirmation_lifecycle_units_20261112.xml`：59项通过；包含取消、退出、回执替换、清理后确认、观察阻塞期间取消、确认提交并发取消、旧会话取消新世代、重复取消和清理。其后增加的锁内重读时间等改动由下述统一验证覆盖。
- 统一报告 `logs/acceptance/foundation_mapping_confirmation_lifecycle_20261112/report.json` 已完成：`complete/all_passed/source_unchanged=true`。框架658、运行管理164、任务313、组件627、建图98项通过；7包构建、9项隔离ROS预览、离线语音和故障矩阵通过，无跳过。报告 SHA256：`77d8eb9365e208c0991fc9164d4dff29e35f7e6c4020308eee96afd69e7781e8`。
- 原生新图预览确认取消 READY 后旧上下文不可用；清理前上下文已失效，实际 `/cmd_vel` 发布者为0，无害子进程及执行器已清理。
- 统一检查完成后，收尾仅调整 `Runtime.cancel_startup()` 的回调锁范围及其竞态测试。针对全部运行管理测试和新图初始化测试复查，`mapping_confirmation_runtime_lock_20261112.xml`：197项通过，无失败/跳过。对应 `.json` 记录两处变更的源码摘要、上次统一报告摘要和 JUnit 摘要。其余源码与统一报告一致；没有无意义重复全套检查，也不把旧统一报告冒充最终改动的测试。
- 保留上次报告，不覆盖或累加重叠集合。

## 尚未完成

正式组件拆分、固定安装版本的启动和探测、真实生产者账本、服务端确认收据与 Manager 建图接入、完整部署激活/回退仍待完成。原服务默认控制链没有切换，Action 运动入口没有开放；本批不是 W1—W6 整体完成或新版实车验收。
