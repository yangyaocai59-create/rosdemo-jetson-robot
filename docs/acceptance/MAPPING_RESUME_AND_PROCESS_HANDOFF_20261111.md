# 建图进程交接与恢复文件校验续作

日期：2026-11-11。需求归属：W1/W2/W3/W4。进程及文件单元检查仅使用临时文件和无害子进程；新增ROS检查只允许隔离localhost域、假导航服务和测试端点，不启动设备或真实建图、寻物运动。

## 与已封存版本的关系

`foundation_next_six_source_bus_v5_20261111`仍是已完成18包构建及7项隔离检查的软件检查点，其源码和安装树未修改。本文记录的是之后的工作区补丁，不能直接沿用v5收据宣称这些补丁也已构建或实车通过。v5未切换生产部署，六项未完成清单仍有效。

## 进程清理

新增`tools/tasks/mapping_process.py`，由原`mapping_adapter.py`持有的原始Popen调用，不创建第二个Manager，也不接受任意PID停止请求。

- 保留原SIGINT等待12秒、SIGTERM等待5秒的顺序；没有增加SIGKILL、放宽停车或底盘保护。
- 只在原登记leader仍存活且PGID匹配时发送信号；wait期间leader已退出，则不再向可能复用的PGID发停止信号。
- 正常leader退出后仍核对其登记组是否消失。组仍存在或查询失败时保留UNKNOWN和cleanup_errors，禁止正常交接。
- 输出是`registered_mapping_launch_group_only`范围的schema 1记录。退出、组消失和`cleanup_verified`分别保存；内层`stopped_verified`固定null，不把进程事实变成真实车轮停车。
- 原mapper的导航/监督器交接与四轮证据继续分别检查；这个补丁不证明所有外部DDS客户端或其他会话组均已消失。

`result_contract.py`校验新增可选记录的schema、精确布尔值、nullable事实、有限信号顺序和范围；只有leader退出及组消失均明确为true，才能声明该组清理完成。清理未确认却漏掉cleanup_errors的结果被拒绝。无新字段的历史结果仍标作旧协议语义，没有合成新证明。

定向结果：`next_six_mapping_process_handoff_20261111.xml`48通过、`next_six_mapping_process_contract_20261111.xml`31通过；任务服务集合`next_six_mapping_process_tasks_20261111.xml`313通过。集合重叠，不相加。

## 地图恢复输入

新增`rosdemo_auto_mapping/saved_evidence.py`，恢复建图CLI与独立静止重载共用：

1. 地图四文件必须为非空普通文件，匹配记录SHA256；如有bytes字段还须匹配精确整数大小。
2. 流式读取有单文件128MiB上限，读取期间增长会拒绝；整个四文件读取后重新核对身份，避免早先成员在后续读取时变化。
3. 元数据JSON为普通文件、最大8MiB，实际读取也受限；重复键、NaN/Infinity、错误根类型拒绝。
4. `pose_fresh_at_save`只有布尔true可作同位置输入事实；坐标必须是三个有限数值，不接受bool代替数字。不修改或修复调用者的实际位置。
5. 去掉恢复CLI中承担地图SHA检查的运行时assert，所有检查在Python -O下仍生效。已有地图、起点和指针不被校验器改写。

这是磁盘内容和保存位姿输入校验，不是当前实车仍在该位置的证明，也不是SLAM内存加载确认。移动后仍须重新定位和现场RViz核对。

定向结果：`next_six_saved_evidence_20261111.xml`25通过，包含实际优化模式子进程拒绝损坏文件；建图包纯单元集合`next_six_room_mapping_units_20261111.xml`92通过。

## 统一验证入口补齐

`tools/validation/next_six.py`现在明确列出7个已审阅的建图包单元文件，导入ROS类型/launch类，但不调用rclpy.init或执行launch。强制pytest的test_*.py规则，排除integration_*.py实车/launch工具；环境为localhost域144。该集合加入统一报告，非零、无跳过结果才算通过。

结果输入/进程交接后续补丁仍须完成最终统一软件记录和新版本冻结；不得把补丁前的`next_six_mapping_resume_closeout_20261111`报告改写为补丁后完整验证。

## 建图导航目标身份

建图节点继续使用原来的单个`NavigateToPose`客户端，外包现有`NavigationTransport`，不创建第二个Manager或导航执行器。发送前登记实际UUID，接收、取消、终态均核对同一任务/调用/UUID；既有action_epoch、监督器暂停、取消和四轮停车检查保留。

`setup.py`从`tools/framework`与`tools/skills`复制5个规范源码文件到安装包的共享core，不另维护一份分叉实现。`navigation_identity.py`先核对安装路径及已缓存模块路径，缺文件、软链接或混用旧overlay时拒绝。它验证磁盘导入路径，不证明进程内存代码身份；发布冻结的只读源码、构建与安装清单仍须独立核对。

状态/保存记录使用`state_schema_version=2`，增加`task_id`和嵌套schema 1的`navigation_identity`。网页Manager任务继承`ROSDEMO_TASK_ID`；独立CLI按本次session目录生成稳定任务ID。此身份不授予运动，不代替独立定位上下文或真实停车证据。

定向`next_six_mapping_goal_identity_20261111.xml`38通过；加入身份加载检查后的建图纯单元集合`next_six_room_mapping_identity_units_20261111.xml`96通过。它们与此前集合重叠，不相加。真实ROS隔离检查入口为`run_mapping_navigation_ros_preview.sh`：只调用`/test/foundation/mapping/navigate`，核对两个不同UUID、成功终态、取消回执不能当终态、实际取消终态及executor回收；`/cmd_vel`发布者必须为0。

可选统一ROS构建现在包含7包和8个隔离检查，其中包含原Manager—源观测—最终出口组合及新增建图动作身份检查。候选构建使用清理过的环境和固定Humble underlay，不继承当前工作区overlay、PYTHONPATH或shell启动钩子；编译器组清理未确认时即使退出码为0也拒绝继续预览。这个7包候选检查仍不能替代18包完整冻结构建。

### 原生消息兼容问题及首次失败记录

`next_six_mapping_identity_build_20261111`的7包构建、规范core复制、前7项隔离ROS检查及离线集合均通过，新增建图动作检查失败，因此该总报告`all_passed=false`，保持原样。根因是本次新增的UUID解析只接受Python int；实机安装的Humble生成`UUID.uuid`为`numpy.ndarray(uint8)`，因而在发出假目标之前拒绝了合法UUID。

修正参照既有寻物`nav_cancel_identity.py`的整数索引换算，接受真实uint8值，仍拒绝布尔、浮点、越界、非16字节及全零UUID。未更改现有寻物解析器、导航门控或底盘参数。新增回归直接构造已安装Humble的UUID类型，不启动ROS节点。首次定向回归还暴露其独立运行时少加了包路径，保留`next_six_actual_humble_uuid_20261111.xml`；补齐测试fixture路径后，`next_six_humble_uuid_fixed_20261111.xml`10项通过。这个fixture问题不属于生产UUID修正。

后续只重建受影响的建图包并复核假动作端点；最终冻结版本需重新绑定统一离线记录及完整构建结果。上述首次失败不能被后续成功报告覆盖或改名为通过。

受影响包重建及假动作复核已通过，见`logs/acceptance/next_six_mapping_uuid_native_fixed_20261111/report.json`。新的独立安装路径用于此复核，没有修改首次失败的install或报告。构建和预览进程组均确认清理，executor无异常且正常退出；真实`/cmd_vel`发布者为0。此结果只证明隔离假服务，不是实车建图验收。

## 交接轮询的身份异常

收尾复查发现：共享导航包装器在读取`handle.status`时会拒绝身份冲突，原`MappingStopHandoff.poll`没有捕获这个新边界的异常。现已将该异常记录为`goal_error`并锁定`goal_unknown`，继续按原停止流程收集事实，不让ROS轮询异常退出，也不把后续“又能读到终态”当作清除先前身份不确定性的理由。

`next_six_mapping_status_unknown_20261111.xml`5项通过，包含状态getter先抛错、随后恢复为CANCELED时仍不释放交接的场景。此补丁晚于v6源码冻结，不能用v6构建收据覆盖它，最终软件交付须使用包含该补丁的新冻结版本。

## 最终软件检查点：v7

路径：`/home/jetson/rosdemo_software_releases/foundation_next_six_mapping_handoff_v7_20261111`。

- 源码release_id：`7f8db3448a5ce6436890b2debddeb878a9ef21a0a911c8e37ddd2df6bdeeebf8`。
- 安装树摘要：`11ef990743b07cbf797b17e511e5b140520c6ec8736425f734bedfd9f4f6ac18`。
- 18个实际colcon包全部构建完成，耗时约445秒；编译器进程组清理确认。源码前后核对、锁定依赖和源码到安装产物绑定均通过。
- 新安装的Guard六个规范文件、建图五个规范文件与冻结源码逐字节一致；八项隔离检查后源码/安装清单仍一致，没有新增、修改或删除文件。
- 八项检查：最终出口、定位网关、导航来源、独立观测、来源回收、launch路由、原Manager持续控制链、建图导航身份。全部通过；仅假设备/服务、localhost域和测试速度话题。
- Manager链路记录38个非零测试输出，撤销后的13个样本均为零；executor无异常并确认关闭，所属tap和Guard均已回收，未知最终交接继续保留DRAINING与所有权。真实`/cmd_vel`发布者为0。
- 建图假动作完成两个不同UUID目标的成功及取消；取消回执不充当终态，executor正常回收，无实际速度发布。

汇总：`logs/acceptance/next_six_frozen_mapping_handoff_v7_closeout_20261111/report.json`。原始驱动脚本也保留，可审阅其严格的源码清单、安装SDK和结果核对规则。

### 离线完整批次与单项复测必须分开

`next_six_mapping_v7_final_20261111`中框架614、运行管理97、任务服务313、建图98项通过；其他组件618项中617通过，1项失败。离线语音和24类故障检查通过，前后代码清单相同。集合有重叠，不将数字相加。

该失败来自`test_speech_stops_owned_descendant_on_all_exit_paths[shutdown]`的测试工具：原子进程已消失时，`/proc/<pid>/stat`读取抛出`ProcessLookupError`，夹具只处理了`FileNotFoundError`。相同源码的精确单项复测通过，见`next_six_v7_audio_proc_recheck_20261111.xml`。**原完整批次all_passed仍为false，没有改写成全绿**；最终汇总只在确认唯一失败就是该案例、其他集合全通过、单项复测匹配、代码绑定一致后，明确记录`targeted_recheck.accepted=true`。不是宣称无失败的完整批次。

后续测试工具修订应将两类已消失的进程错误均视为“不再运行”，再验证，不延长生产停车/租约期限。这个测试工具可靠性问题尚待单独修订，不据此更改音频业务逻辑或宣称硬件可听性已验收。

### 中间收据保留

- v6完整18包构建成功，但它不含后续交接getter修正；旧汇总因工作区代码已推进而拒绝绑定。它不是最终交付版本，原收据未重写。
- v7首次一次性检查驱动在build_receipt文件创建前读取，记录FileNotFoundError后退出，未启动ROS；第二个严格驱动因离线批次未全绿拒绝继续。两份失败报告保留。
- 最终closeout驱动等待收据出现且构建结束，仅接受上述唯一案例的独立复测；八项ROS检查只在最终接受后执行。没有覆盖早先报告、重用失败输出目录或放宽运行保护。

## 仍需完成的软件装配

| 工作 | 当前限制 | 后续要求 |
|---|---|---|
| 新图零速准备 | RuntimeManagedControl仍拒绝map_room；没有地图时不能伪造READY上下文 | 把受控新图初始化、首次地图/发布端观测与人工确认接入原Manager；验证前始终禁止非零 |
| 正式服务装配 | server默认没有execution_guard，launch仍默认legacy | 同一Manager装配Authority、独立观测、私有定位入口、确认收据和唯一最终出口；证明独占Nav2与退出交接 |
| 全部定位消费者与技能 | 建图共享目标身份已接入，不等于完整SkillRunner/Action受理迁移 | 同一epoch绑定准备、路径、返航、照片可选坐标、网页及语音；逐步迁移，不开放旁路 |
| 发布切换 | 完整冻结构建不等于实际服务加载或激活 | 停止交接、状态兼容、原子切换、启动登记及回退事务；无法确认时保持拒绝 |
| 测试工具与硬件 | 音频/proc夹具仍有消失竞态；没有做本轮实物测试 | 单独修订夹具；软件装配完成后再安排静止设备和移动验收 |

**本检查点未激活部署、未提交Git、未启动真实设备/导航或移动车辆。W1—W6仍未全部完成。**

后续工作区复查已修订上述音频/proc夹具，并发现、修正准备超时、有效标志类型、确认历史容量和音频组清理问题。见[架构复查记录](FOUNDATION_ARCHITECTURE_REVIEW_20261111.md)。新统一离线报告通过；v7冻结内容及本页原始失败事实未改写，新补丁不借用v7构建结论。
