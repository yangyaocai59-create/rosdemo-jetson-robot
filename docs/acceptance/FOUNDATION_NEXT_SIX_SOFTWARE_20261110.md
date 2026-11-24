# 六项基础框架的软件实现与隔离验证记录

日期：2026-11-10。需求：[六项任务书](../architecture/FOUNDATION_NEXT_SIX_WORK_PACKAGES_V1_20261110.md)。

## 当前交付的准确含义

本批实现共享核心、可信回调适配、可执行验证入口及ROS端口，并持续补强C++来源采集、同一Manager的整链路组合和锁定依赖构建。下文的四包、六包、14包及17包属于各自历史记录；当前完整冻结计划为18包，结果须查独立构建收据。[最新组合与冻结说明](RUNTIME_CONTROL_AND_FROZEN_BUILD_20261110.md)列明当前边界。当前是**隔离软件集成版**，没有将现有机器人生产控制链替换为新框架。不能把“各项都有实现”写成“六项全部达到生产/整车验收”。

用户要求先软件、后实车：本批没有打开串口/麦克风、没有启动机器人栈、没有发送真实导航目标/底盘速度、没有清除底盘故障、没有烧录固件、没有提交Git。一次ROS验证仅运行新Guard和假数据收集器，固定测试域/localhost、输出`/test/foundation/cmd_vel`；实际`/cmd_vel`发布者为零。

## 代码交付

| 工作包 | 实现与验证入口 | 当前边界 |
|---|---|---|
| W1 | `framework/motion_authority.py`、`authority_protocol.py`、`authority_ipc.py`、`lease_supervisor.py`、`navigation_source.py`；`tasks/authority_guard.py`；`src/rosdemo_motion_guard/` | 租约/最终Gate/IPC/车辆互斥/健康监督/原始速度年龄均可执行；Manager支持可信注入生命周期，ROS适配仍仅允许测试输出，未接管真实速度链 |
| W2 | `framework/localization_epoch.py`、`readiness_receipt.py`；`src/rosdemo_localization_context/` | 先失效、撤销、停轮后执行原生ROS转发；四入口私有映射可选，尚未接入默认runtime，不宣称检测全部旁路重定位 |
| W3 | `skills/contracts.py`、`runner.py`、`artifact_store.py`、`synchronous_contracts.py`、`adapters/existing_search.py` | typed合同、单调用/超时隔离、停止交接、证据引用；默认delegate使用同步合同记录，仍不在后台spin同一ROS节点，Action运动仍关闭 |
| W4 | `validation/faults/`、`validation/next_six.py`、`foundation_ros_preview.py` | 固定24类定向不变量、源码冻结、真实ROS隔离预览；不是24类故障全部部署条件的认证 |
| W5 | `framework/release_manifest.py`、`installed_release.py`、`tools/foundation_release.py`；`release_inventory.py` | 源码快照、完整安装树观测、启动器文件证明、加载身份登记、回退分析；不把安装观测当作可复现构建或进程内存证明，activate仍拒绝缺乏停止交接的包 |
| W6 | `voice/interaction.py`、`planning/process_provider.py`、`provider_worker.py`、`task_gateway.py` | 音频互斥、世代化播报、固定子进程mock提案、确认后委托同一Manager；未下载/启用新模型，无实际扬声器验收 |

代码中`tools/...`在表中缩写为对应包名。核心单元导入没有设备或ROS初始化副作用。

## 已验证的不变量

- 过期租约、过期执行健康或过期原始速度不能靠迟到的续期/心跳恢复。
- 同一车辆身份的Authority不能用不同状态目录并行启动；通过Linux抽象Unix socket互斥，服务重启不恢复旧租约。
- 本机IPC限报文大小、连接数和等待时限；重复JSON键、非有限数、未知操作拒绝；同Unix用户/root属于可信边界。
- 控制循环不等网络或磁盘：ROS适配的IPC读取独立线程，输出回调只读内存快照并执行本地截止检查。
- 来源更换/速度重放/时钟回退使来源会话失效。碰撞保护/平滑器重复输出不能把已过期的原始导航输入变新。
- 定位变更先撤销旧上下文；正常建图revision更新不误当作重定位。`load_ack_verified`默认false，不把外部收据说成SLAM内存证明。
- 人工确认是独立动作；地图/目标/epoch改变使旧确认不可提交；已接收请求的重复查询保持原身份。
- 相同技能调用幂等；超时或清理未知保留占用；旧回调不能作用新调用。运动终态没有停车证据时也不释放调用。
- 同任务两帧确认独立于深度/居中；证据存储深复制并限制容量，不读取历史目标位置。
- 语音播报和模型提案不具有运动授权。模型结果需既有白名单校验和独立确认；提交未知只查询同一request，不能重发。

## 发现并修正的问题

1. 旧`.gitignore`的`core.*`会排除真实Action源码`src/rosdemo_skill_bridge/rosdemo_skill_bridge/core.py`，清单可能漏文件。改为根目录core转储和数字后缀转储；加入回归。
2. 原源码allowlist未包含ament_python无扩展名的`resource/<package>`标记。补上精确包名/目录规则，不能借此纳入任意无扩展名文件。
3. 新Guard初次构建的`data_files`使用绝对源路径，被colcon拒绝。改为工作区相对依赖路径；保留失败日志并用独立安装目录重建。
4. 新Gate需处理首次IPC数据尚未到达的零输出阶段，不能因此永久锁住从未激活的Gate；而已使用会话的IO中断仍失效。
5. Guard需校验ROS实际解析后的输出名，防止CLI remap把预览话题改成真实输出。
6. 新Session初版缺少任务完成后的明确交接，以及完成请求的防再执行登记；已补齐。显式新任务必须使用新fence和新确认，不能用旧租约激活。
7. 新照片薄适配区分照片保存失败与技能回调返回；不因回调正常结束就报告照片成功/停车。
8. 完整组件回归中的两项VAD测试在系统Python中缺少sherpa_onnx。现有`.venv-voice`有正确依赖，改用该解释器执行同一文件全部6项；未安装额外依赖、未修改ASR算法。
9. Manager授权接入复核中发现：即便Guard自身不持锁做观测，如果Manager在取消登记锁内调用观测器，仍可能阻塞取消。已将许可前观测移到独立取消锁之外，再在线性化发许可时复查token；新增“预约观测阻塞”和“许可前观测阻塞”两种真实等待器验证。
10. 源码快照必须保留vendored许可证/NOTICE，已补无扩展名许可文件的白名单与检查。
11. 授权与旧记录释放必须分两阶段：先核对停止交接但保持Authority为DRAINING，再持久化释放旧所有权，最后重新采集新鲜证据并提交Authority释放。新增旧记录fsync失败、正确提交顺序和全局提交未知三类验证，防止前一阶段写盘未确认却允许第二个owner。
12. 实际929文件源码快照发现发布清单错误复用IPC的16KB上限。改为独立8MB发布清单上限，未放宽IPC；新增240文件且清单超过16KB的实际打包/验证/版本登记用例。首次不完整源码目录保留`PACKAGING_INCOMPLETE`。

## Manager生命周期接入

`Manager(..., execution_guard=...)`是可信代码注入参数，HTTP和环境变量不能选择此对象。注入时强制使用支持的LaunchPermit。`ManagerAuthorityGuard`在本轮preflight后、spawn前预约租约，在许可前复核上下文与最终出口观察；许可仅允许初始化，实际激活仍要求独立新鲜健康/生产者交接。

准备取消、准确任务取消、异常启动、维护取消均先尝试撤销。Guard撤销抛错不跳过原SIGINT，同时锁定新任务并在状态中单独报告。错误任务/凭据不撤销其他任务。终态和人工确认释放旧占用前，还必须通过新Authority的独立交接；旧result中的`stopped_verified=true`不自动释放新租约。

`finish`只准备释放；`commit_release`在旧所有权unlink/fsync成功之后运行，并重新检查新鲜证据。旧记录持久化失败时，Authority仍DRAINING；提交未知时旧记录可能已释放，但独立授权保持锁定且Manager进入维护，不自动重试新任务。这不是跨进程/跨文件原子事务，故障后仍需明确恢复核对。

观测/交接supplier在短登记锁之外调用；即使可信supplier卡住，取消登记仍能返回并使迟到任务不执行。supplier仍须设计为本机内存快照，不能让新控制循环依赖HTTP/磁盘。

`next_six_manager_binding_20261110_initial.xml`与`..._hardened.xml`记录接入演进；最后一项阻塞许可复核补充用例以最终统一回归为准。当前server没有构造真实传感器/发布者/停止证据supplier，默认`execution_guard=None`保持原支持链，不能把可注入接口说成生产速度链已部署。

## 统一验证入口

仅在Jetson工作区运行软件验证；不会发实体任务：

```bash
cd ~/rosdemo_jetson_ws
source /opt/ros/humble/setup.bash
python3 tools/validation/next_six.py --run --build-ros \
  --output "$HOME/rosdemo_jetson_ws/logs/acceptance/next_six_$(date +%Y%m%d_%H%M%S)"
```

输出目录必须全新。该命令不是建议现在重复执行：本批已经执行的记录见下方。默认不带`--run`只说明用法。当前`--build-ros`构建六个直接相关包到报告目录，不覆盖工作区现有`build/install`；完整18包冻结构建使用独立的`foundation_release.py`流程。隔离预览使用localhost测试域，无真实运动目标。VAD由已有语音虚拟环境运行，输入官方音频文件/静音与假管道，不打开麦克风。

统一入口首轮报告：`logs/acceptance/next_six_unified_20261110/report.json`。后续Manager接入与清单补充报告为`logs/acceptance/next_six_unified_20261110_final/report.json`；两阶段释放后的冻结报告为`logs/acceptance/next_six_unified_20261110_release/report.json`。报告记录代码清单前后摘要、各子集结果、安装核心文件一致性及隔离预览。文档不计入测试期间代码冻结，最终全源码清单另行采集。

前序记录保留：

- `logs/acceptance/next_six_20261110_initial.xml`：新增模块首轮75项。
- `logs/acceptance/next_six_faults_20261110_initial/`：24类首轮定向记录。
- `logs/acceptance/foundation_20261110_next_six/`：第一次扩大框架回归。
- `logs/acceptance/camera_skills_voice_planning_next_six_20261110.xml`：保留系统解释器两项依赖失败。
- `logs/acceptance/camera_skills_voice_planning_next_six_20261110_corrected.xml`与`voice_endpoint_next_six_20261110.log`：分环境复测。
- `logs/acceptance/next_six_ros_preview_20261110_initial/`：第一次安装后隔离输出验证，61个授权测试样本，撤销宽限之后7个零样本。

这些集合相互重叠，不累加为总数。第一次ROS预览不是最终冻结源码的验收；最终以统一报告对应源码清单为准。初始构建日志在本批汇总目录另行保留。

完整回归之后的清单规模补丁仅修改`framework/release_manifest.py`和对应`test_next_release.py`，差异集已自动核对；`logs/acceptance/next_six_release_scale_20261110.xml`的10项定向检查通过。其余未受影响集合没有为刷次数而重跑；最终来源与组合证据见汇总目录`delivery_summary.json`和`source_inventory.json`，不把此前冻结报告改写成修复后全量重跑。

## 源码快照命令

以下工具只管理明确指定的新目录：

```bash
# Jetson：创建独立源码快照，不删除历史数据、不部署服务
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py prepare \
  --output "$HOME/rosdemo_software_releases/foundation_source_$(date +%Y%m%d_%H%M%S)"

# Jetson：只读核对，替换为实际创建的路径
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py inspect --release /实际快照目录
```

输出的父目录须已存在。快照不含模型/地图/照片/口令/运行日志；snapshot是源码备份，和之前仅列hash的inventory不同。`installed_tree_digest=null`、`hardware_verified=false`、`motion_enabled=false`保持真实含义。`activate`不会凭源码快照切换机器人；`rollback-plan`不清除旧任务、锁或撤销记录。

## 仍须继续的软件迁移与验收

### 后续接入批次（2026-11-10）

本批继续补齐了三个具体端口和完整安装观测，未替换当前实车控制链：

- W1：`framework/navigation_ingress.py` 与 `rosdemo_motion_guard/source_adapter.py` 将实际 DDS publisher GID 和 source_timestamp 绑定到已激活的新导航会话。下游反复输出新消息不能重置旧 raw 速度的生成时间；开始前的缓存、来源更换、时间重放/跳变会使来源失效。适配器不申请/激活/续期租约，仍需要可信运行管理器核对生产者交接。Twist 本身不提供任务身份。
- 本机 Humble 的 Python executor 实际只传消息、不传 MessageInfo，首轮真实 ROS 预览由此失败。改用 `rosdemo_navigation/velocity_source_tap` 的公开 rclcpp MessageInfo，新增只读 `VelocitySourceSample` 消息承载真实 GID/源时间/本地源序号；既有 RobotTask Action 未改类型。改正后隔离记录为 `next_six_native_source_cpp_20261110/report.json`。不回退为仅按节点名推断来源。
- Authority IPC 的 reserve/health/activate/renew 现在额外要求 Manager 专用的内存 capability，IPC schema 2 承载；生产者 LeaseReceipt 不含该凭据。snapshot/精确撤销/有租约的 submit 保留低权限入口。凭据不进入 argv、状态、日志或照片；同 Unix 用户/root 仍属于可信边界。
- W2：增加原生 ROS 端口、容量 1 的公开入口队列和协调器；四类变更共享“先失效、撤销、停止，再转发”的流程。实际消息和服务已在假 SLAM 后端的隔离 ROS 中核对。运行管理器必须提供可信采集器和明确的新对齐确认；默认 runtime 尚未装配此端口。
- W3：修正取消与回调结果提交的竞态；在同一个短锁中决定终态，取消不能被迟到成功覆盖。增加实际墙钟等待上限，注入时钟不走时也不会无限等待；非有限/回退时钟、错误 schema 均不能变成成功。回调线程仍不能被强杀，未确认清理继续占用。
- 默认生产 delegate 寻物入口已用 `SynchronousSearchContracts` 包裹现有回调，记录统一 SkillRequest/Result、调用/父调用身份及上下文摘要。所有 ROS spin 仍由原线程拥有，未切到后台 Runner；现有执行器继续执行超时、取消及最终清理。报告仅保留最近 32 次摘要，完整调用事件仍在本轮日志中；这层记录不构造新的授权或停车证明，旧模式仍明确标记 legacy schema 2。
- W5：完整工作区 17 个 ROS 包已在独立 build/install 构建，当前部署目录未改变。新增 `installed_release.py` 与 `foundation_release.py attest-install/inspect-install`，记录整个安装树、执行位、额外/缺失文件和具体前缀，提供启动器文件证明。源码、安装快照、进程实际加载仍是三件事；本工具不假定 colcon 安装可搬迁，也不把构建期间可变源码称为已证明的可复现输入。
- W6：网页 `VoiceBridge` 与自动 `SpeechOutput` 已共享同一个 AudioInterlock，保留原线程锁和 CLI 文件锁。合成到播放的转换不释放所有权；未知子进程清理阻止下一轮录音/播报，取消/失败播放仍有回声冷却。无扬声器实物可听性结论。

相关记录：`next_six_localization_audio_20261110.xml`、`next_six_native_ports_20261110.xml`、`next_six_cpp_capability_20261110.xml`、`next_six_localization_ros_20261110/report.json`、`next_six_full_install_20261110/`。首轮统一报告 `next_six_native_integration_20261110/` 保留 MessageInfo 失败和新增包 README 导致的清单差异，不能把它标为整体通过；其中其余子集结果仍可按原始源码/范围复核。修正后的新冻结报告另起目录，不能只保留最终通过记录。

仍然没有 server 默认的最终速度链/受控定位全套装配，不能把本批端口验证改写成整车部署验收。下面的后续事项按这个边界解读。

修正后的冻结统一报告为 `next_six_native_integration_20261110_corrected/report.json`：框架490、运行管理32、任务服务294、相机/技能/语音假数据/规划/验证工具607项通过，VAD在现有语音虚拟环境6项通过，24类固定故障定向检查通过；四包构建、安装核心字节一致性及三段隔离ROS检查通过，代码清单前后相同。各集合重叠，不累加为总数。

完整回归之后，仅补强请求schema严格类型与音频正常退出后的进程组核对。`next_six_schema_audio_cleanup_20261110.xml`的71项定向检查通过。正常主进程已被回收但进程组仍存在时，不再向可能复用的数值PGID发送信号；保持音频ERROR并报告清理未确认。请求schema的`True == 1`不能绕过版本检查。组合证据须同时核对统一报告、补丁路径清单与定向报告，不宣称这是补丁后又全量重跑。

必须明确保留以下事项，不能因本批检查通过就打开Action运动能力：

1. 把**真实**Nav2→碰撞→雷达保护→最后授权出口连成单一必经路径；补真实来源GID、启动与清空旧速度缓存的采集适配；覆盖遥控与建图入口。
2. 将W2受控定位回调接入原生ROS话题/服务，处理所有可更改定位/地图的入口；目前仅回调边界，不能把事后观察称为先失效。
3. Manager生命周期已提供可信Guard接入并验证假进程；继续为server装配实际发布者、执行器健康和停止交接采集器，随后核对持久化失败/服务退出下的全链行为。当前默认server仍沿用原有安全链。
4. 分批把同步生产技能迁移到新Runner；ROS spin/线程归属需要单独适配，不能把既有会自旋的回调直接放后台并同时自旋同一节点。
5. 构建并冻结完整机器人安装产物，而不只是两个新包；第三方节点记录launcher attestation，核对状态schema和全套回退。
6. 实际扬声器到货后验证可听性和回声。真实模型Provider的选择/下载/资源配置仍不属于本批mock证明。

软件完成后还需静止设备/真实浏览器/受控移动验收。现有实车历史记录不适用于自动宣称新控制链已通过。当前不存在“整个架构已经没有软件问题”的结论。

### 运行观测与任务来源批次（2026-11-10，软件隔离）

新增 `runtime/control_observations.py`、`control_ros_observer.py`：独立读取雷达、轮式里程计、四轮反馈、TF、监督器及最终出口状态，保存源生成时间、单一发布端身份和定位上下文。读取缓存不刷新源年龄；缺源、源替换、时钟变化和过期拒绝授权。监督器 schema 2 增加单调生成时间、序号和会话字段，保留原业务字段与控制规则。

新增 `runtime/navigation_tap.py`、`control_velocity_source.py`：每任务独占固定二进制的只读 DDS 元数据采集进程，校验文件摘要与实际端点；取消仅置停止事件，回收由所属工作线程完成。正常退出后不向可能复用的 PID/PGID 发信号。来源适配不发布速度、不创建 Nav2 客户端、不自行续租。零速度观察仍须与真实导航目标台账、独立四轮停车联合核对。

`ManagedTaskControl` 组合原 Manager Guard、有限准备阶段、执行健康、来源阶段与续期；慢速发现之后再次核对输入和输出状态。默认 server 尚未启用此组合，控制链默认仍是 legacy。

本批原统一检查 `logs/acceptance/next_six_runtime_observation_20261110/report.json` 在编译期间中断，保留 incomplete；`interruption.json` 记录恢复时源码未变。其框架546、运行管理75、任务服务299项通过；组件613通过、1项旧文本匹配检查失败。修正仅该检查，6项定向通过，见 `next_six_runtime_observation_20261110_preview_corrected.xml`。不能把原报告改写为全通过。

恢复编译6包成功，安装核心字节一致；6项隔离检查（最终出口、定位网关、DDS来源、独立观测、来源进程生命周期、launch构造）通过，记录在同目录 `resume_software.json`，运行前后源码清单一致。launch仅构造，ROS仅 localhost 测试域和 `/test/foundation/` 输出，未启动硬件或实车控制链。这些定向集合相互重叠，不相加。
