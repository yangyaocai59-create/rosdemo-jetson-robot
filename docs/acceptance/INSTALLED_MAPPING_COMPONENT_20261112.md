# 新图固定组件启动与真实 SLAM 隔离核验（2026-11-12）

## 本批结论与范围

补齐 `Runtime → MappingPreparationOwner → InstalledMappingComponent → 原 Popen` 的固定启动路径。只启动一个已核对安装清单的异步 SLAM 进程，不调用全栈 bringup，不创建底盘、雷达驱动、Nav2、探索器或速度发布者。构造和 attach 都不启动进程。

实际启动了既有 v7 冻结安装中的 SLAM，输入来自 localhost 域 147 的合成扫描和 TF；**没有启动实体传感器、底盘或行驶任务**。停车、生产者静止和授权事实使用显式假采集器，因此结果不证明真实最终速度出口或四轮停止链。

本批同时发现并修正一个原模拟发布者未覆盖的兼容性问题：SLAM Toolbox 2.6.10 的 `SlamToolbox` 和 `LoopClosureAssistant` 各创建一个 TF broadcaster。即使 `enable_interactive_mode=false`，图发现中仍有两个 `/slam_toolbox` 的 `/tf` 发布端。此前新图观测器要求恰好一个，实际启动会被误判为 `MAPPING_OBSERVATION_INVALID`。

## 代码与调用关系

- `tools/runtime/mapping_component.py`：固定安装组件、参数/环境核验、单次启动、原句柄清理适配。
- `tools/runtime/manager.py::attach_installed_mapping`：在原 Runtime 显式装配；不创建第二个任务管理器。
- `tools/runtime/mapping_preparation.py`：继续作为准备、取消和进程清理的唯一所有者。本批没有旁路其零速、期限或取消检查。
- `tools/framework/mapping_publishers.py`：读取并绑定完整的 SLAM 发布端集合。
- `tools/runtime/mapping_observations.py`：实际 map/TF 观测使用集合身份；记录首次异常类型和有界说明，后续消息不覆盖原始原因。
- `tools/framework/mapping_bootstrap.py`、`localization_epoch.py`：接受并校验集合身份，禁止新会话复用上轮任一端点。
- `tools/validation/installed_mapping_component_preview.py`：明确 opt-in 的真实安装 SLAM + 合成输入测试。不是机器人操作命令。

受信装配端必须提供原部署环境、安装清单、独立零速采集器、实际图/TF 就绪采集器和上下文失效端口。HTTP 请求不能指定可执行文件、shell 命令、环境变量或假就绪回调。正式 server 尚未调用这个装配入口。

## 固定启动规则

只允许下列安装内路径：

| 文件 | 路径 |
| --- | --- |
| SLAM 程序 | `slam_toolbox/lib/slam_toolbox/async_slam_toolbox_node` |
| 新图参数 | `rosdemo_exploration/share/rosdemo_exploration/config/mapper_exploration.yaml` |
| 补丁声明 | `slam_toolbox/share/slam_toolbox/rosdemo_runtime_patch.json` |

1. 构造和实际启动前均复核安装树；参数及补丁文件另做有界读取和摘要检查。配置要求单一 `slam_toolbox.ros__parameters`，拒绝重复 YAML 键、通配节点配置和额外节点作用域。
2. 要求 `mode=mapping`、实际时钟、固定 `map/odom/base_footprint`、`/scan` 和关闭交互模式。拒绝 `map_file_name/map_start_pose/map_start_at_dock`，即使字段值为空也不接受，避免旧图配置被误用于新图。
3. 按启用的地图渲染参数核对安装补丁功能声明。安装清单及声明不是加密签名，也不单独证明进程加载的所有动态库或补丁实现。
4. 只使用显式复制的 ROS 环境，不继承任意 `ROS_ARGS`、`ROS_NAMESPACE`、`LD_PRELOAD`、Python 钩子或 shell 初始化脚本。动态库/ament 路径仍是部署端受信输入，需要后续完整发布校验。
5. 原四个受控修改入口按本轮 session 派生私有前缀；`/map` 和 `/tf` 保留实际数据输出。这是协作式入口隔离，不是 DDS 认证，也不宣称封闭了所有 ROS 服务或参数修改途径。
6. 日志必须是新文件，权限 0600，不覆盖旧证据；`start_new_session=True`、关闭继承 FD、stdin 禁用，直接执行绝对程序路径，没有 shell。
7. 子进程返回后先保留原句柄，不做可能抛错而丢失句柄的日志收尾。仍由原准备所有者调用原进程组清理，清理已确认后才关闭父进程日志 FD。进程退出不等于轮子停止。
8. 同一组件仅尝试一次启动。启动返回不确定仍保留故障/占用，不能靠“没有 PID”推断不存在子进程；不会自动重试或解除故障。

## 两个 TF 发布端如何核对

新观测形状：

```json
{
  "node": "/slam_toolbox",
  "map_gid": "48位非零十六进制GID",
  "tf_gids": ["排序后的TF GID 1", "排序后的TF GID 2"]
}
```

- 恰好一个 map 发布端；SLAM TF 集合允许 1–2 个，必须节点名、根命名空间和消息类型正确。
- TF 集合排序、去重验证，并与 map GID 互斥；数量超限、零 GID、重复 GID、错误命名空间或采样中途变化均拒绝。
- 绑定后任何端点增减/替换都锁定异常；不是每次随便挑“第一个”发布端。
- 新图会话不能复用旧会话的 map 或任意 TF 端点，包括辅助可视化发布端。
- 原 `tf_gid` 单端点历史证据仍可读，不原地升级为更宽身份；现有定位模式的单端点合同保持原规则。
- 集合是发现层身份，不证明每条 TF 消息的来源，更不构成恶意 DDS 发布者防护。仍需真实地图、TF 源时间、原进程及独立零速证据。

## 已保留的失败与修复记录

1. `logs/acceptance/installed_mapping_component_20261112/report.json`：首次真实安装试验失败，原观测器拒绝两个 TF 端点；子进程和执行器已清理。
2. `installed_mapping_component_diagnostic_20261112/report.json`：补充首次原因记录，明确为 `expected exactly one SLAM TF publisher`；不覆盖首轮证据。
3. `installed_mapping_component_verified_20261112/report.json`：集合修正后已经收到实际地图与两个 TF GID，但测试适配器把 Humble tf2 的整数 0/1 直接当严格布尔返回，准备器正确拒绝。修正测试适配器的类型转换，不放宽准备器合同。
4. `installed_mapping_component_final_20261112/report.json`：通过。真实 SLAM 产生 map/TF，新图上下文 READY，修改入口私有化，`/cmd_vel` 发布者为 0，原 mapper 进程组清理确认，会话 RETIRED、上下文 INVALID，ROS 执行器清理确认。

真实 SLAM 来自 `foundation_next_six_mapping_handoff_v7_20261111/install`；冻结目录未修改。Runtime/观测器/协调器是本次工作区源码，报告分别记录安装树身份和源码摘要。**这不是新统一安装包已冻结、部署或激活的证明。**

定向验证 `mapping_component_publishers_20261112.xml`：276 项通过；包含原 Runtime 接入、真实无害子进程、配置/二进制变化、旧日志保护、取消期间迟到句柄、双 TF 端点与旧会话复用拒绝。早期 86 项集合与后续集合有重叠，不相加。

统一回归 `logs/acceptance/foundation_installed_mapping_component_20261112/report.json` 已完成，`complete/all_passed/source_unchanged` 均为 true：框架678、运行管理224、任务313、其他组件627、建图98项通过，另有离线语音、故障矩阵、7包构建及9项隔离ROS预览通过。各定向集合与统一集合重叠，不相加。报告 SHA-256：`b155e3011816cc294d0b472037b83d87bb024f0c15f2a6fc993fd1a71e557261`。

统一报告中的源码清单覆盖本批组件、观测器、合同、测试和独立真实SLAM预览脚本。真实安装SLAM预览是前述独立报告，不计入9项合成/假后端预览。统一检查期间仅更新文档，没有修改被验证代码。

## 尚未完成的软件接入

1. 常驻底盘/雷达/最终出口与每轮 SLAM 的组件拆分、生产者目标账本和暂停证明，必须和同一 Runtime 连接。当前 `prepare_mapping` 仍拒绝现有整栈；不放宽这条互斥来凑就绪。
2. 正式网页 `server.py` 的完整 `execution_guard`、上下文与确认凭证装配；Manager 的 `map_room` 授权仍明确拒绝未实现接入。
3. 建图执行器沿用同一已准备 SLAM 会话，不能再自行启动第二个 bringup；任务结束、保存地图和上下文退役须成套衔接。
4. 新统一安装发布、实际加载证明、受控切换与回退仍待完成。默认控制链未切换，Action 运动未开放。

因此 W1–W6 仍不能标记整体完成，也不能以本次隔离结果直接开始新版实体移动验收。
