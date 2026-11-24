# 锁定依赖、取消收敛与完整构建核对

日期：2026-11-10。依据：[W1—W6任务书](../architecture/FOUNDATION_NEXT_SIX_WORK_PACKAGES_V1_20261110.md)。本记录区分软件实现、隔离集成和真实部署，不包含设备或运动验收。

## 本轮改动

| 路径 | 作用 |
|---|---|
| `tools/framework/frozen_dependencies.py` | 仅从已有本地 Git 对象恢复锁定提交和补丁，封存第三方源码及收据 |
| `tools/framework/frozen_build.py` | 18包完整冻结构建、colcon包根发现、编译进程组唯一回收、源码/安装对应核对 |
| `tools/framework/release_manifest.py` | 独立上限的流式文件摘要，普通工程8MiB限制不变 |
| `tools/framework/localization_epoch.py` | 慢撤销回调不能覆盖较新的故障/定位变更状态 |
| `tools/tasks/managed_task_control.py` | 慢输入及续期回调绑定原任务；取消先停止原来源，再请求独立撤销 |
| `tools/runtime/control_velocity_source.py` | 停止后的迟到消息不再刷新样本，明确区分撤销竞态与真实协议错误 |
| `tools/validation/managed_control_ros_preview.py` | 同一Manager、授权、真实DDS采集进程及最终测试出口的持续联合检查 |
| `tools/validation/release_inventory.py`、`tools/foundation_release.py` | 忽略标记与依赖恢复命令纳入发布流程 |

未改两帧确认、0.35阈值、盲搜不读历史目标、0.15m/s及0.40rad/s上限、固件及既有底盘保护。没有启动实际底盘、雷达、相机、麦克风或真实Nav2目标；没有提交或推送Git。

## 检查结论

统一软件报告：`logs/acceptance/next_six_locked_dependencies_closeout_20261110/report.json`，代码清单前后相同，全部子检查通过。

| 集合 | 本次结果 |
|---|---|
| 框架 | 597通过 |
| 运行管理 | 94通过 |
| 任务服务 | 302通过 |
| 相机、技能、语音假数据、规划及验证工具 | 615通过 |
| 语音端点 | 已有语音虚拟环境的离线检查通过，不使用麦克风 |
| 固定故障矩阵 | 24类定向检查通过；不代表任意部署条件均已认证 |

另有取消顺序的26项定向结果 `next_six_source_cancel_order_20261110.xml`，与统一集合重叠，不累加。历史失败、无用例收集及修正后记录分别保留，不能只分发最后一个通过文件。

## 冻结输入及构建

本次新发布目录：

`/home/jetson/rosdemo_software_releases/foundation_next_six_locked_complete_v3_20261110`

源码release_id：`b3dd60f74df160d19863e8a5509165d29d14e4fe52b5d84b82be5685d4e126fd`。

锁定依赖树摘要：`1cb7bbeeea5186580faa2dedd639b2edffbe8e93d69825f0b2a6710bb6c0059b`。恢复不联网、不修改两个原始第三方Git工作区，不复制其临时/未跟踪文件。各仓库提交及补丁后tree见`dependency_receipt.json`。

18包计划包含自有14包，以及`slam_toolbox`、`explore_lite`、`explore_lite_msgs`、`multirobot_map_merge`。`karto_sdk`是slam_toolbox包内SDK，不单独计作工作区安装包。

v3实际18包编译完成，编译器退出0且进程组清理已确认，但后置核对拒绝：隔离检查准备脚本导入冻结源码时生成6个`__pycache__`文件。原manifest列出的源码内容未变，额外文件仍违反冻结清单，因此v3保持失败；没有删除缓存后追认。报告为`logs/acceptance/next_six_frozen_complete_v3_20261110/report.json`。

旧记录：第一次依赖恢复因上游37MiB示例资源超过普通文件上限而失败；第二次实际18包编译完成，但旧计划把包内SDK误计为第19个包，最终绑定拒绝。相应目录和不完整标记保留。现在只对锁定上游文件设置64MiB流式检查上限，并修正包发现；没有放宽IPC或普通源码限制。

## 隔离检查的边界

联合检查运行真实ROS消息、真实Unix IPC、继承FD健康报告、所属C++只读DDS元数据进程及安装的最终Guard，但传感器、四轮反馈和导航台账是固定测试夹具。输出仅允许`/test/foundation/`，localhost隔离域，实际`/cmd_vel`发布者必须为零。

持续检查要求至少20个非零测试输出且跨越0.7秒，覆盖多次续租；原Manager取消后检查归零、来源回收。最终交接证据故意未知时，必须保留DRAINING和旧任务占用。不能把这一项写成真实停轮、真实Nav2独占或生产上线证明。

前一轮`sustained_v2`隔离检查记录38个非零样本、撤销后11个零样本，安装树未变化。取消时出现的泛化样本错误是本轮新增修正的触发证据；补丁后的结果以新冻结目录下报告为准。最初长输出目录造成Unix socket路径过长，发生在ROS链路启动前，原失败报告保留；socket现使用唯一所属短临时目录，报告仍使用稳定长路径。

## 尚不能宣布六项完成的部分

| 未完成项 | 影响及当前限制 | 后续代码/验证入口 |
|---|---|---|
| 新图的零速初始化、随后获取真实定位上下文 | 受控组合明确拒绝`map_room`，不能伪造已有地图身份 | runtime/managed_control、PreparationSupervisor、定位上下文协调器；先假SLAM隔离验证 |
| 正式server全套装配、独占Nav2与最终出口迁移 | 默认server未启用新组合，launch默认legacy；不得只插入并行速度发布者 | server构造、RuntimeManagedControl、受控navigation launch；隔离后再静止设备核对 |
| W2网关与服务端人工收据接入全部实际入口 | 现有隔离网关通过不代表已拦截所有原生重定位入口 | localization_context/coordinator及readiness_receipt，HTTP/语音同一受理链 |
| MappingAdapter及Action生产受理 | 同步寻物合同已有记录，Action运动能力仍关闭 | skills适配、原Manager、原NavigationTransport，保持同一ROS线程归属 |
| 发布切换与实际进程加载交接 | 安装树证明不能替代加载证明，activate继续拒绝仅源码发布 | release/install/load身份及停止交接事务；先fake进程验证 |
| 扬声器可听性、回声及实际模型预算 | 软件互斥/mock不证明实体效果，不自动下载启用模型 | voice/interaction、输出适配及planning白名单提案；硬件验收另行安排 |

负责人为对应工作包实施者，具体分派参见原任务书。以上前五项含后续软件工作，不能统一标成“只差实车”。本轮未要求用户开始实车验证。

## 历史v3失败复核（Jetson端）

```bash
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py inspect \
  --release ~/rosdemo_software_releases/foundation_next_six_locked_complete_v3_20261110

# v3已有额外缓存文件，这条应拒绝；不要删除缓存后追认通过。
python3 ~/rosdemo_jetson_ws/tools/foundation_release.py inspect-frozen-build \
  --release ~/rosdemo_software_releases/foundation_next_six_locked_complete_v3_20261110
```

这两条均非实车任务命令。当前没有要求PC开启RViz或浏览器，也不需要用户插拔设备。

## 11月11日：文件与目录一起封存

v3暴露的问题已补强：普通源码及锁定第三方源码的目录也去掉写权限，构建前后检查目录不可写。普通Python导入可以成功，但不能生成缓存；核对脚本同时使用`-B`。不宣称这些权限可以防御同用户主动chmod或root修改。

定向检查首次34通过、1个主动篡改夹具因为移动只读目录而失败；修正夹具在篡改前主动改变目录权限后，该用例通过。保留`next_six_source_directory_seal_20261111.xml`与`next_six_source_directory_fixture_20261111.xml`。第一次统一检查同时记录了该已知失败及期间夹具变更，保留原失败，不重新标为通过。

新的冻结目录为`/home/jetson/rosdemo_software_releases/foundation_next_six_sealed_v4_20261111`，release_id为`3d5d6756e2c66e0e1e617db54c0cf82a5a203e10f0919db4cfcca5afedbbd473`，第三方依赖摘要不变。修正后的统一检查为`logs/acceptance/next_six_sealed_directories_closeout_20261111_corrected/report.json`；新构建与7项隔离检查汇总为`logs/acceptance/next_six_frozen_sealed_v4_20261111/report.json`，必须读取complete/all_passed及各子报告，不能仅凭本段路径推断通过。

修正后的统一检查已通过：框架600、运行管理94、任务服务302、其他组件615项，离线语音和24类故障定向检查通过，前后代码清单一致。目录封存及夹具更改后的代码有独立新报告，不把11月10日的通过记录直接沿用到补丁后。

### v4结果与任务订阅回收修正

v4的18包完整构建通过：源码前后相同，编译器退出0、进程组清理确认，1205个安装文件，安装摘要`363e61a1fb1e51550e89d6c15fd59f2563dd20fd849bc61cec36fae55f09417d`。前6项隔离检查通过，最后的原Manager联合检查失败，因此原聚合报告保持`all_passed=false`，不能把“构建成功”写成整批通过。

联合检查首先在等待阶段因COMMAND_STALE退出；夹具当时只发一次READY_PAUSED，与生产的持续activation_pump不同。修正夹具后，实际已进入NAVIGATING并持续提交新鲜测试速度，但取消时ROS执行器抛出InvalidHandle。该记录保留在`logs/acceptance/next_six_managed_ready_pump_20261111/`，时间记录表明测试命令来源约8—11ms，问题发生在取消回收而非视觉推理。

实际问题：tap后台回收线程调用destroy_subscription，与Humble执行器取消息并发。修正为runtime持有固定只读source_bus订阅；每任务仅注册/解绑不可变的tap/session，停止后的旧包不能作用下一任务。节点及服务级观测实体须在executor停止/join后销毁。新检查也记录执行器线程异常，不能把线程崩溃误计为正常回收。

该修正的51项定向检查通过，包含50次会话复用仍仅一份订阅、关闭与回调并发、旧包隔离、禁止替换活动owner、注册表容量及既有来源/Manager规则，见`next_six_source_bus_retirement_20261111.xml`。新统一检查及最终冻结结果必须单列，不改写上述失败。

### v5冻结入口

v5目录：`/home/jetson/rosdemo_software_releases/foundation_next_six_source_bus_v5_20261111`；release_id：`2c388ec90592061d5490b521413a71d5140a3ee8cbad3ae970b0cccd404047c6`。最终统一软件检查为`next_six_source_bus_final_20261111/report.json`，框架600、运行管理97、任务服务302、其他组件615项及离线语音/24类故障检查通过，代码清单前后相同。新增检查要求executor.shutdown明确返回完成，同时没有执行器线程异常，才认作正常清理。

源码逐文件差异见`next_six_source_bus_v5_source_delta_20261111.json`；构建及7项隔离检查的最终聚合入口是`next_six_frozen_source_bus_v5_20261111/report.json`。核对驱动本身保存在同级`next_six_source_bus_v5_checks_driver_20261111.py`，仅使用固定隔离脚本，检查前后验证整个安装树，不切换部署。

v5最终结果：18包构建通过；源码/安装对应关系及编译器回收通过；7项隔离检查全部通过，前后整个安装树相同。安装摘要为`88ad6ef0928b55e6aaf9189188ba89dbee6714e7a591dadc2ea9dca61a69a85f`。原Manager联合检查记录38个非零测试输出、撤销后11个零输出，执行器无异常、shutdown明确完成，tap/Guard/执行器正常回收；最终交接未知时继续占用，实际`/cmd_vel`发布者为0。这里的零反馈来自隔离夹具，不是实体停车证据。

当前通过版本的只读核对命令，Jetson端执行：

```bash
python3 -B ~/rosdemo_jetson_ws/tools/foundation_release.py inspect-frozen-build \
  --release ~/rosdemo_software_releases/foundation_next_six_source_bus_v5_20261111
```

该目录是本批隔离软件检查点，默认server/launch及Action运动开关未改变。前文“尚不能宣布六项完成”表仍有效；尤其新图初始化、实际服务/确认收据装配和部署切换仍含软件工作，不得将它们全部改写成“只差实车”。
