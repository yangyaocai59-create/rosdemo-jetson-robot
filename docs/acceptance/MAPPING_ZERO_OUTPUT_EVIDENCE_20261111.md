# 新图准备的实际零输出与停车证据

日期：2026-11-11。衔接 [新图初始化](MAPPING_ZERO_INITIALIZATION_20261111.md)，属于 W1/W2/W4；正式运行入口仍未切换。

## 接入审查发现的缺口

原 `/motion_authority/output_state` 的 `ready` 表示出口适配器与图发现正常，并不表示最近一次速度发布确实完成。若发布线程卡住而状态线程继续运行，仅凭 ready 不能断言输出为零。

新图初始化上批已能校验 `final_output_zero`，但真实采集端必须提供独立依据，不能硬编码为 true。本批补这个源头以及 Runtime 的组合采集器。

## 实现

### 最终速度发布记录

`src/rosdemo_motion_guard/rosdemo_motion_guard/node.py` 中的 `PublicationJournal`：

- 发布之前清空可用记录，捕获本机单调时间，并登记顺序号。
- 只在 `publisher.publish()` 成功返回后记录六个实际 Twist 分量。
- 发布进行中、抛错或时钟回退时返回无可用证据；失败后不自动恢复。
- 状态线程读取记录不刷新源时间。慢发布不能在返回时重新盖章而伪装为新鲜。
- 不持有记录锁等待 ROS 发布，因此状态查询不会被发布 IO 锁住。
- 该记录证明适配器完成了 publish 调用，不证明底盘收到消息，更不证明机械车轮停稳；后者仍由独立四轮反馈检查。

现有状态 schema 1 兼容增加 `publication`，为 null 或 `{schema_version, sequence, generated_monotonic_s, velocity}`。原状态的 `received_monotonic_s` 保持原含义，不能代替 publication 源时间。速度链、TTL、最大速度、发布频率和硬件保护未改。

### 只读 Runtime 采集

`tools/runtime/control_ros_observer.py` 把原生状态中的 publication 原样送入 `RuntimeControlObservations`。原状态没有此字段时可保持旧接口兼容，但不能为新图准备提供零输出证明。

`tools/runtime/control_observations.py` 增加：

- 严格校验 schema、顺序号、六分量有限数值、单调时间；布尔值不作数字。
- 使用原源时间计算年龄，沿用输出 0.1 秒阈值。
- null 清除当前可用记录，但保留最后顺序号和内容用于反重放；旧记录不能在 null 后复活。
- `output_publication()` 同时核对原状态、新 publication、当前唯一出口端点及各自新鲜度。

### 新图零速组合检查

`tools/runtime/mapping_zero.py` 的 `MappingZeroCollector` 复用上述独立 store，不依赖已有 map/TF，因此新图尚未生成时也不必伪造定位就绪。

调用 `collect(ticket, since=本次变更开始时间)` 时核对：

1. 同 boot/authority 的新鲜快照必须为 `IDLE`，无任务上下文、来源或命令；`RESERVED` 也不允许，避免准备期间另一个所有者激活。
2. 原生发布记录新鲜，六个速度分量精确为零，端点身份和状态有效。
3. 四轮从本次开始时间起满足原有独立停止窗口：至少四个不同样本、跨越至少 0.5 秒、间隔不超过 0.2 秒、速度不超过原阈值。
4. 实际生产者所有者提供同 change/boot/authority 的新鲜 quiescent 事实。不能用“已发取消”或“页面显示暂停”替代。
5. 生产者检查之后重读输出和轮速，再取授权快照；身份/修订号变化或回调耗掉新鲜度时拒绝。

结果只形成上一批初始化合同，不创建预约、续租、导航目标或速度。`since` 由受信所有者固定，轮询不能不断改为当前时间。尚未有充分轮停窗口时返回未停止，协调器继续有限等待。

## 验证记录

定向报告 `logs/acceptance/mapping_zero_publication_units_20261111.xml`：66 通过。覆盖发布阻塞/失败/源时间、完整分量、复制隔离、非零输出、旧记录、null 重放、授权状态、慢采集、采集中轮子启动及生产者身份变化。随后补充了原生回调元数据传递检查，纳入统一验证。

本批统一报告：`logs/acceptance/foundation_mapping_zero_output_20261111/report.json`。隔离最终出口预览额外订阅真实安装节点的 publication，检查非零测试输出和撤销后零输出记录；只读采集预览使用假四轮、假生产者和假授权，与实际 ROS 状态回调组合。不接真实硬件。

最终统一结果：`complete=true`、`all_passed=true`、`source_unchanged=true`。框架658、运行管理137、任务313、组件627、建图纯单元98通过；离线语音和故障矩阵通过，未跳过。7包独立构建及9项隔离ROS检查全部通过。定向测试与统一集合重叠，不相加。

报告SHA256：`ff8f177c2445f2528eefd30475a2a56e1b13e96654d17048d56c9ced7d94e12a`。

安装出口预览收到68条原生发布记录，撤销等待窗口后有6条零发布记录及7条零速度订阅记录；实际 `/cmd_vel` 发布者为0，所拥有子进程已清理。另一个隔离ROS预览通过新 `MappingZeroCollector` 从假设备源组合生成新图准备证据。以上数字仅是本次测试采样数量，不是实时性或物理制动保证。

## 未完成与后续接法

本批没有声称原 TaskManager 已完成装配。下一步正式 Runtime 必须负责原 paused mapping 栈进程、独立授权服务器、实际生产者静止事实以及取消/清理，再把本 collector 和既有 `RosMappingBootstrapObserver` 绑定到同一个 `LocalizationChangeCoordinator`。不能把生产者端口写成恒 true；当前隔离用例中的假事实只能用于测试。

原默认控制链未切换，`RuntimeManagedControl.prepare` 对新图任务的拒绝仍保留。还需接通一次确认收据、实际上下文失效、建图技能以及部署加载登记。此前 v7 和上批候选安装目录保持原样，不包含本批新修改。未提交 Git、未启动设备、未发车。
