# 运行控制组合、导航台账与冻结构建

日期：2026-11-10。范围：软件、无害子进程、假设备与隔离 ROS；不含实车验收。

## 本批实现

| 文件 | 职责与边界 |
|---|---|
| `tools/framework/navigation_observation.py` | 把原 NavigationTransport/NavigationGoalLedger 投影成版本化、有限大小的实际目标观察；不是新导航客户端 |
| `tools/framework/execution_health.py` | 健康通道显式协商报告版本 2，附带目标台账；继续核对原 Popen 的逐包 Unix 内核凭据 |
| `tools/runtime/control_quiescence.py` | 联合实际目标状态、原始来源零速、独立四轮反馈与新鲜输入检查；不授予租约 |
| `tools/runtime/managed_control.py` | 给同一个现有 Manager 装配具体运行端口、来源生命周期、启动收据和联合检查；不构造第二个 Manager |
| `tools/framework/frozen_build.py` | 从只读源码快照构建全新 colcon 安装前缀，并记录源码/构建命令/整个安装产物之间的对应关系 |

默认 `server.py` 仍未开启受控运行组合，默认 ROS launch 仍为 legacy；Action 运动入口继续关闭。新增构造器不是绕过发布、定位与控制链检查的发车入口。

## 导航观察协议

受控 Manager 在继承 FD 的 bootstrap 中协商 `schema_version=2`；旧报告版本 1 仍只用于明确的旧适配，不能给受控组合降级使用。ACTIVE 回执独立沿用其自己的版本 1，不能混淆成租约令牌。

每条版本 2 健康报告附 `navigation`：

```json
{
  "schema_version": 1,
  "task_id": "task-id",
  "goal_count": 1,
  "goal": {
    "invocation_id": "navigate-1",
    "goal_id": "00112233445566778899aabbccddeeff",
    "state": "active",
    "accepted": true,
    "submission_uncertain": false,
    "cancel_requested": true,
    "cancel_accepted": true,
    "terminal_status": null
  },
  "closed": false,
  "error_count": 0
}
```

上例已收到取消回执，但目标仍未结束，不能作为 idle 或四轮停车证据。只有空台账、实际 terminal 或 rejected，且未关闭/无传输错误，才可能参与阶段交接。目标接受状态、终态整数、调用序号和真实 UUID 必须一致；拒绝布尔值充当版本/计数、未知状态、缺失台账、计数回退、未解决目标被替换、旧 UUID 复用和终态复活。首次必须为空台账，不能附着已经发车的旧客户端。

台账来自现有生产 NavigationTransport 的 `control_observation()`，不是从局部 `handle=None` 推断。它能证明可信执行器的本轮目标观察；不能证明其他 DDS 客户端绝不存在。取回数据是深拷贝，消费者不能修改通道里保存的台账。

## 同一 Manager 的具体端口

显式组合的构造顺序为：已有 runtime 节点及独立观测 → `RuntimeManagedControl` → 原 `Manager(execution_guard=control)` → `control.attach_manager(manager)` → 最后开放受理。所有对象由同一个服务拥有，不为每个技能新增 Manager。

- 构造不启动 ROS、设备或子进程。任务合法准备时才创建所属的只读 DDS tap，启动等待在取消短锁之外。
- 启动收据核对同一 Manager 持久化许可后的任务、原 Popen、健康通道注册对象及服务身份，不把网页状态或随机字符串视为真实许可。
- 阶段交接结合实际新鲜报告、台账、来源端点和零速、至少 0.5 秒四轮连续静止。慢端口消耗掉时效后拒绝交接；不能拿较早成功快照授予非零输出。
- 任务结束先撤销、停续期与停止来源。来源进程和组清理未确认时，不能仅凭执行器报告提前释放所有权。外部最终交接采集器仍须核对导航终态、监督器暂停、四轮、所有相关进程与旧锁。
- 新组合当前明确拒绝 `map_room`：新图尚不存在时不能伪造已验证定位上下文来预约。零速新图准备协议仍待接入。

## 冻结构建命令（仅软件）

在 Jetson 执行；不启动相机、雷达、底盘、导航或任务，不改变现有 install/current 指针。

```bash
# 创建新目录中的源码快照，包含允许清单内未跟踪源码；已有目录会拒绝。
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py prepare --output /绝对路径/新发布目录

# 从本机已存在的 Git 对象恢复锁定第三方源码，再应用并核对锁定补丁。
# 不联网，不改变原第三方工作区、HEAD、索引；缓存缺失则拒绝继续。
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py stage-dependencies \
  --release /绝对路径/新发布目录 --cache-root ~/rosdemo_jetson_ws

# 默认只显示计划；--run 才从该快照构建全新 install。
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py build-frozen --release /绝对路径/新发布目录
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py build-frozen --release /绝对路径/新发布目录 --run
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py inspect-frozen-build --release /绝对路径/新发布目录
```

源码必须与原 manifest 全量一致，不能夹带额外文件、symlink 或可写源码文件。构建只加载固定 `/opt/ros/humble`，不继承旧 PYTHONPATH、AMENT_PREFIX_PATH、LD_LIBRARY_PATH 或 BASH_ENV；整个源码工作区的 ROS 包均入选，不使用 symlink-install。完成后封存新安装目录的写权限，再记录文件内容与实际模式。源码变化、编译超时/失败、安装混装都会保留失败证据并拒绝宣称通过，不删除残留目录重试。

构建对应关系不等于可复现构建、所有系统依赖冻结或进程内存代码证明；报告分别保留 `reproducible_build_verified=false`、`loaded_processes_verified=false`、`motion_authorized=false`。原有 `activate` 继续拒绝仅凭源码切换部署。

### 锁定依赖与构建进程补强

锁定的 `slam_toolbox` 与 `m_explore_ros2` 从本地 Git 对象缓存恢复到新发布目录的 `dependency_sources`，验证 commit、补丁摘要、应用后的 Git tree、文件摘要和权限。恢复只在新的临时仓库执行；不在原有脏工作区执行 checkout、reset、apply 或 add。上游许可证和文档一并保留。较大的上游示例资源使用单独的 64 MiB 流式文件检查上限；普通工程文件仍为 8 MiB，IPC 大小限制不变。

包发现遵循 colcon 的包根边界：发现 `package.xml` 后不继续把包内 SDK 误算为独立工作区包，并尊重 COLCON/AMENT/CATKIN_IGNORE。当前计划为自有 14 包、锁定第三方 4 包，共 18 包；旧的 14 包/17 包证据不扩张成这一批的完整构建证明。

编译器使用独立且登记的进程组。超时或中断先结束该组、核对回收，再保留失败收据；正常主进程退出但组仍存在时保持“清理未确认”，不向可能复用的 PGID 继续发信号。构建失败目录不删除重试，新修正须使用新发布目录。

原 `foundation_next_six_complete_dependencies_20261110` 保留大文件上限失败；`..._v2_20261110` 的实际 18 包编译完成，但旧计划误计包内 `karto_sdk`，因此收据明确拒绝 source-to-build 验证。两者均不能被后来的修正改写成发布通过。

11月11日续作又补齐目录写保护：仅把文件改成只读，仍允许Python导入在可写父目录生成`__pycache__`。v3的18包编译完成，但核对脚本自身导入冻结源码生成6个缓存，最终源码清单拒绝，原收据保留。新打包同时封存source及锁定依赖的目录写权限；构建/检查均禁止写字节码，检查目录权限漂移。没有删除缓存后追认v3成功。源码封存针对普通可信运行用户，不宣称同用户主动chmod或root恶意修改不能绕过。

### 同一 Manager 的整链路隔离检查

`tools/validation/run_managed_control_ros_preview.sh INSTALL OUTPUT ROOT` 组合原 Manager、实际 Unix 授权 IPC、继承 FD 的执行健康、所属 C++ 只读 DDS tap、独立观测和安装的最终测试出口。假设备、假导航台账及速度话题全部位于 localhost 隔离域和 `/test/foundation/` 下，不打开硬件、不创建真实 Nav2 目标；实际 `/cmd_vel` 发布者必须为零。

检查包含跨越多次续租的非零测试输出、由原 Manager 取消后归零、来源进程回收，以及最终交接未知时保留 DRAINING/所有权。它证明 L2 软件链路，不证明真实车轮停车或部署启用；即使提供的安装目录可通过文件摘要检查，也不会自动宣称源码与构建绑定。

正常取消先设置原任务自己的来源停止事件，再执行撤销 IPC；停止后的晚到样本不再更新来源状态。已经在执行的提交仍须经过 Authority，撤销后的提交被拒绝；仅本次停止之后的明确租约失效不再追加泛化的 ROS 样本错误。其他协议、端点和时间错误继续使来源失效。

来源生命周期继续补强：不再在任务tap回收线程内销毁ROS订阅。每个runtime节点对固定source_bus只持有一份只读订阅，每次任务仅绑定/解绑自己的tap_instance与source_session；旧包不能进入新任务。注册表最多8个固定话题，同话题同时最多一个ingress，默认组合只用1个。task关闭时不增长订阅数量；节点所有者在executor停止并join后才销毁节点/服务级观测实体。`RosControlObserver.close()`同样属于服务关闭阶段，不能当作任务取消操作。

隔离夹具的等待激活现在持续发READY_PAUSED，与生产activation_pump一致；原夹具只发一次启动包，在准备阶段可能消耗其年龄窗口，不能把它当作连续就绪。增加有界的授权提交时间记录，且隔离执行器线程异常会使检查失败，不能把“线程已退出”直接视为清理正常。没有修改命令、健康、租约或传感器时限。

定位变更和续租的慢回调还须核对原 ticket/任务/来源绑定。旧调用结束时发现状态已变更，必须拒绝，不能把新故障覆盖成等待停车，也不能轮询下一任务的健康通道。

## 验证记录和剩余事项

- `next_six_navigation_quiescence_20261110.xml`：75 项，实际 Unix 通道/无害进程及假导航目标、独立观测，含取消回执不等于终态、旧停车窗口不复用、慢发现结果过期。
- `next_six_runtime_manager_ports_20261110.xml`：46 通过、3 项测试夹具 setup 名称被旧 pytest nose 插件误调用，保留首次记录；更名后该 3 项定向通过，见同名前缀 `_corrected.xml`。没有修改生产逻辑绕过检查。
- `next_six_frozen_build_ports_20261110.xml`：22 项；封存写权限追加定向 9 项见 `next_six_frozen_build_sealed_20261110.xml`。集合重叠，不累加。
- 冻结统一报告 `next_six_goal_ledger_frozen_build_20261110/report.json`：框架577、运行管理86、任务服务300、组件614项通过；语音离线及24类故障检查通过，检查前后代码清单相同。统一检查之后追加“真实目标终态优先于局部句柄”保护：相关125项通过，见 `next_six_terminal_phase_hold_20261110.xml`；再补强无效阶段导致健康通道永久失效，15项定向通过，见 `next_six_health_invalid_phase_20261110.xml`。不把补丁后定向检查描述为又一次全量回归。

健康版本2的有效阶段取决于真实台账：导航已终态但局部handle尚未清除的短窗口，执行器发送OBSERVING以保持零速。若还有未解决目标却报告READY_PAUSED/ARMING/OBSERVING/CAPTURING，则拒绝该报告并使通道保持失效；不能通过下一条看似正常的心跳恢复原租约。FINALIZING可以报告未决目标，但只用于撤销与收尾，不能续期或证明停轮。

本批仍不宣布 W1—W6 全部完成。后续软件迁移包括：新图的零速准备协议、默认/显式 server 的全套定位网关与确认收据装配、真实最终出口链与独占导航生命周期、完整部署和已加载版本交接、逐批技能/Action 接入。最终统一版本通过后，再单独安排静止设备与实车移动验收。
