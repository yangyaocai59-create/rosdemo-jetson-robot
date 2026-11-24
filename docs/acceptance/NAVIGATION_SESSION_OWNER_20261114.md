# Nav2 原会话所有者、运行参数观测与清理交接

日期：2026-11-14。对应 W1/W2/W4/W5 的软件续作；**不是 W1—W6 全部交付或新版实车验收**。

## 本轮实现

| 文件 | 职责 |
|---|---|
| `tools/runtime/navigation_session.py` | `OwnedNavigationSession`：原 Popen、安装清单、本轮配置、定位会话、取消/超时、状态及清理的唯一软件所有者。 |
| `tools/runtime/navigation_observer.py` | 只读 ROS 服务及图检查；生成启动覆盖后的预期参数，逐项核对实际返回值。没有目标、速度发布或生命周期变更接口。 |
| `tools/runtime/manager.py` | 在原 Runtime 注册、准备、取消、结束导航会话；阻止重复栈和未完成交接的模式/地图切换。 |
| `src/rosdemo_navigation/navigation_owner_api.json` | 安装版能力标记，严格限定 `lease_source_v1`、候选输出及不拥有最终出口。旧安装没有标记时拒绝启动。 |
| `tools/runtime/tests/test_navigation_session.py`、`test_navigation_observer.py` | 生命周期、竞态、原句柄、实际参数合同及请求清理检查。 |
| `tools/validation/navigation_observer_ros_preview.py` | 真实 ROS 服务传输、模拟 Nav2 后端，检查参数改变和重复发布者拒绝。 |
| `tools/validation/navigation_installed_ros_preview.py` | 安装版真实 Nav2、合成地图/激光/里程计/TF；不发目标、不连接设备。 |

默认生产启动入口没有改成这一候选模式；没有新建第二个 Manager，也没有开放托管建图、Action 运动或发布激活入口。

## 启动与原会话绑定

原 `Runtime.attach_mapping_navigation()` 先使用已完成的 `mapping_task_evidence()` 验证：

- 原 SLAM 所有者、组件和 Popen 没有被替换，原会话仍可确认。
- 定位仍是本轮 READY live mapping session。正常地图修订可以变化；boot、epoch、publisher、departure 等身份不能变化。
- 任务文件摘要和安装树属于同一发布。安装树有导航和 motion_guard 依赖，固定启动文件及 DDS 配置均列入清单。
- 安装标记的类型和键严格核对；重复 JSON 键、以数值冒充布尔等不接受。

注册本身不启动进程。`prepare_navigation()` 再检查重复栈、当前定位及新鲜零输出/停轮/生产者静默证据，然后独占写入只读私有参数副本与日志。之后固定使用：

```text
/usr/bin/python3 -s /opt/ros/humble/bin/ros2 launch <安装版 navigation.launch.py>
  control_backend:=lease_source_v1 enable_motion:=false
  params_file:=<本会话私有副本> dds_profile:=<安装版 UDP 配置>
```

这段仅说明内部 argv，**不是给操作员直接执行的发车命令**。环境显式构建，只使用指定安装包及系统 Humble 路径，排除环境中无关的工作区/Python 覆盖，不读取任意 shell 启动脚本。

启动前登记尝试；取消期间迟到返回的 Popen 必须先保留再报告失败。启动返回不明确时保留 `SPAWN_UNCERTAIN`，没有自动重试、按名称清进程或新进程接管。

## 就绪证据不再等于进程存在

`RosNavigationProbe` 使用原 Runtime 持有并持续 spin 的 ROS node。调用应在其他工作线程执行，不能堵住负责响应的同一 executor callback。它只创建：

- 五个 Nav2 节点的 `GetState` 客户端。
- 配置节点和固定辅助节点的 `GetParameters` 客户端。
- `/navigation/startup_ready` 的只读 Trigger 客户端。

每次采集均重新请求。服务不可用、未完成或生命周期未激活时返回未就绪；旧响应不会刷新成新结果。单次默认最多 0.4 秒；所有未完成请求从 rclpy Client 移除并取消，避免长期积累。请求清理失败使该探针失效；退出时仍尝试清理所有客户端。

检查包含：

1. 必需节点唯一，两个候选速度话题各有一个预期类型/节点名的发布端。
2. 采集前后图身份一致，原会话之后不能悄悄绑定另一组 GID。
3. 五个生命周期状态必须为严格整数 ACTIVE；启动完成标志不能代替实时状态查询。
4. 查询 YAML 明确配置的全部参数，包括两个 costmap 的完整命名空间与插件参数；叠加 launch 对行为树路径、碰撞监控输出等的覆盖，以及固定 guard/lifecycle/startup 参数。
5. 参数键、节点范围、标量和数组类型严格一致；不会将 `0` 当 `false`、将缺失参数当默认正确，或忽略未认识的配置节点。

安装版基础探索配置的隔离实测读取 **10 个节点、173 项参数**。这次真实 Nav2 输入使用基础探索 YAML；矩形任务的 keepout 参数可经同一纯解析和模拟所有者用例核对，但还没有在完整建图任务装配中联合运行。

`verify_current()` 必须由后续可信监督调用者持续调用；没有后台线程自动续租。展示快照不会 poll/reap 原进程，也不会延长观测有效期；超龄后 `runtime_parameters_verified=false`。该字段只表示近期参数观测，**不能用作运动授权**。

## 结束顺序和耐久交接

```text
取消登记 → 等原准备/观测调用退出 → 重新确认独立零输出及停轮
→ 仅清理原导航 Popen 进程组 → 核对 leader exited 与 group gone
→ 写入 navigation_retirement_<session>.json
→ 才能替换 Nav2 / 结束 SLAM 与定位世代 / 切换模式
```

底盘停轮、输出归零、导航进程退出分别取证。没有将 SIGINT、退出码或空进程组当作物理停车证明。

复用原有限时进程组清理；原 leader 已退出后，不向可能被复用的数字 PGID 盲目发信号。清理不确定保留原句柄及占用。交接记录写盘失败，即使 Nav2 已 CLOSED，Runtime 仍显示 `navigation_handoff_pending` 并阻止下一轮；显式重试只重写记录，不重复启动或回收原进程。

## 验证结果与失败记录

最终统一证据：`logs/acceptance/foundation_navigation_session_final_20261114/report.json`。

- `complete=true`、`all_passed=true`、`source_unchanged=true`。
- 框架 **716**、Runtime **328**、任务 **320**、视觉/技能/语音等组件 **628**、建图与导航启动描述 **155** 项通过，无跳过。
- 离线语音、故障矩阵、7 包构建、安装核心/导航标记比对、**12 项隔离 ROS 验证**通过。
- 报告 SHA256：`a3238af2f44a27619fc6ac9a3a61e71bf9179f315c74e91e87d026962394f945`。
- 安装版真实 Nav2：5/5 节点 ACTIVE，173 项参数符合预期，`/cmd_vel` 发布者为 0；原进程组退出及 executor 清理均确认。速度候选观测为零，没有发送导航目标。

定向证据与统一集合重叠，数量不相加。以下失败已保留，未覆盖成通过报告：

| 记录 | 结果及处理 |
|---|---|
| `navigation_owner_initial_20261114.xml` | 46 通过、41 个夹具 setup 错误；旧 pytest nose 插件把辅助函数 `setup` 当钩子，已改名。 |
| `navigation_owner_fixture_fixed_20261114.xml` | 85 通过、2 个夹具清理失败；测试在创建新定位世代后试图让旧 mapper 失效新上下文，产品正确拒绝。改为断言拒绝并仅关闭模拟描述符。 |
| `navigation_owner_observation_20261114.xml` | 修正后相关 89 项通过。 |
| `navigation_observer_units_20261114.xml` | 只读观测与所有者相关 71 项通过。 |
| `navigation_retirement_final_20261114.xml` | 含耐久交接与旧会话结束的 103 项通过。 |
| `foundation_navigation_session_20261114/report.json` | 首次统一验证源码一致；真实构建及当时 11 项 ROS 全通过，组件中 1 项夹具失败：假编译器未生成新增安装标记。 |
| `navigation_pipeline_fixture_fixed_20261114.xml` | 补标记、加入缺标记拒绝路径及 12 项预览检查后，4 项通过；随后完成上述最终统一回归。 |

证据目录属于本机日志，未自动上传 Git。最终回归后仅更新文档。

## 不能宣称已完成的部分

1. **完整 Runtime/server 装配**：仍需把原设备、最终出口、SLAM、Nav2、健康采集、原唯一 Manager、执行器和取消路径接为一套。当前 `map_room` 的托管受理拒绝仍保留。
2. **持久设备和唯一最终输出**：底盘/雷达/EKF/最终门控与每轮 SLAM/Nav2 的拆分尚未整体完成。这里的 Nav2 明确不拥有 `/cmd_vel`。
3. **端到端任务交接**：实际目标账本、任务进程结束、停车、Nav2/SLAM 结束、定位世代退休及下一轮重启还需联合验证。
4. **新冻结发布和激活/回退**：旧 v7 发布未修改；新工作区尚未作为正式发布启用，Action 运动默认关闭。

边界也需保留：ROS 图和服务是合作进程证据，不是 DDS 身份认证；GID 与 Linux PID 的密码学绑定没有实现，`publisher_pid_binding_verified=false`。安装摘要只证明检查的磁盘字节，不证明运行进程的全部已加载代码。合成输入证明上述软件接口和退出行为，不证明真实传感器新鲜度、轮停、导航精度或动态避障。

未启动实体设备、未操作固件、未清故障、未提交或推送 Git。下一批优先完成持久设备/最终出口与原服务装配，再安排整链静止验证；移动测试另行安排。
