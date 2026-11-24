# 新建地图静止初始化：软件实现与接入边界

日期：2026-11-11。工作包 W1/W2/W4 的一部分；不表示六项整体交付。

## 本批解决的问题

已有定位控制接口需要地图身份，但进入陌生环境新建图时没有可供加载的磁盘地图组合。借用旧地图哈希或以随机 session 字符串冒充文件摘要，会使旧上下文和新图混淆。本批为现有定位协调器增加独立的新图初始化操作，没有创建第二个任务管理器。

代码入口：

- `tools/framework/mapping_bootstrap.py`：严格、有限大小的零输出、初始化回执、地图/TF 观测合同。
- `tools/framework/localization_epoch.py`：原有 Authority 中新增 `verify_mapping`；旧磁盘地图确认不能用于新图初始化。
- `src/rosdemo_localization_context/rosdemo_localization_context/coordinator.py`：`initialize_mapping` 和 `confirm_mapping`，仅供受信 Runtime 所有者注入，不从原生 ROS 修改入口开放。
- `tools/runtime/mapping_observations.py`：显式构造的只读 ROS 观测器，不启动设备、不发布速度、不发送导航目标。

## 状态和身份

流程：`INVALIDATING → WAITING_STOP → APPLYING → VERIFYING → READY`。开始先使旧 epoch 失效并撤销；出现矛盾或超时进入 `FAULT`，保留原请求与待处理变更，不自动重试。

1. 只有最终输出为零、无非零授权、轮停已核实、生产者静止的同 boot/change/authority 新鲜证据，才能调用一次静止建图准备端口。
2. 准备端口必须由实际进程所有者实现，负责暂停启动、有限等待和保留所有子进程句柄；返回回执本身不证明进程已退出或车轮停止。
3. 启动前后都复核零速事实，启动返回及后续采集完成都核对截止时间；迟到成功不能标为就绪。Python 不强制杀死阻塞回调，独立输出截止仍必须存在。
4. `VERIFYING` 时由只读采集器取得本次新图、TF、实际出发位姿和发布端身份；人工对齐确认不能代替这些事实。
5. 建立的定位上下文不发放运动许可。后续仍需同一 Manager 预约、准备、授权及独立最终出口检查。

新图上下文使用 `schema_version=2`、`map_identity_kind=live_mapping_session`、`mapping_session_id`，且 `map_bundle_digest=null`。`map_revision` 是实际收到的 OccupancyGrid 消息摘要，**不是磁盘四文件组合摘要**。`departure_pose` 保存实测 map→base_footprint 位姿，不强行覆盖为零。正常地图更新不生成新的定位 epoch。

这些字段属于定位上下文合同；既有任务启动收据也有自己的 schema_version，不能因数字相同而混用。旧消费者必须显式适配，不能用 `None` 绕过地图文件检查。

## 观测限制与拒绝条件

- 历史 transient-local 地图早于采集器创建时间时忽略；新鲜度依据源时间，不依据接收/检查时间。
- 地图、TF、零速、检查结果分别核对年龄和初始化时间，保持各自截止，不统一刷新时间。
- 地图尺寸/分辨率/数据/位姿有限且有效，至少有可用自由格；TF 保留实际平面方向。
- 唯一 `/slam_toolbox` 地图与 TF 发布端须稳定，端点不得沿用上一上下文；同时间戳出现不同地图内容、源时间倒退、墙钟跳变等锁定错误。
- DDS 图身份是协作式发现，不是认证，不证明每个 TF 样本的作者，也不能发现相同发布端内部绕过受控入口的重定位。正式部署仍需封闭原生修改入口并检查受控 TF 链。
- 发布者发现暂缺会阻止确认；不是收到几帧图像就能恢复故障。
- 观测器仅提供事实，不自行撤销已有 READY；实际所有者必须持续监控并在新观测失效时撤销上下文/授权。

## 验证

首批核心用例：`logs/acceptance/foundation_mapping_initialization_units_20261111.xml`，69 通过。

新增采集边界与验证管线用例：`logs/acceptance/foundation_mapping_bootstrap_boundaries_20261111.xml`，44 通过。两份集合有重叠，不相加。覆盖一次启动、无端口拒绝、慢启动/慢复核、旧图确认旁路、严格布尔类型、失效时间、旧端点、实际出发位置、取消观察竞态、重复源消息和内容矛盾。

统一结果及隔离安装构建以 `logs/acceptance/foundation_mapping_bootstrap_20261111/report.json` 为准；执行期间不改源码，失败记录保留。新增原生 ROS 预览使用 localhost 域 146、假 SLAM 地图/TF 和假零输出采集，不连接底盘或启动建图节点。它验证真实 ROS 消息接收和安装协调器的组合，不证明实体停车。

本批最终结果：`complete=true`、`all_passed=true`、`source_unchanged=true`。框架 653、运行管理 112、任务 313、组件 627、建图纯单元 98 项通过；离线语音和故障矩阵通过，没有跳过。7 包独立安装构建及 9 项 localhost 隔离预览全部通过。构建 stderr 仅记录禁用 Python 字节编译的提示，不是编译失败。

统一报告 SHA256：`23819c61f70ed4f7dc0adf49c65e112ca74fc0d72b253d60a204cb144c67f665`。

新增原生预览使用本批安装目录中的 coordinator，测得出发位姿 `[0.43,-0.2,0.1]` 并保留；旧地图被拒绝，同时间戳内容变化锁定 `MAPPING_SOURCE_STAMP_REUSED`，`/cmd_vel` 发布者为 0，执行器线程清理成功、无异常。该目录是候选安装证据，不是已冻结并激活的整车发布。

## 未完成的软件接入

本批不是正式运行入口切换。`RuntimeManagedControl.prepare` 仍拒绝 `map_room`，`server.py` 尚未装配完整单一控制链，原建图执行器仍自行管理原流程。不能仅删拒绝条件就开放。

下一批需由同一 Runtime 实现静止建图栈所有者，连通真实最终出口/轮速证据，将新 epoch 绑定网页/语音一次确认收据，再接入 Manager 建图任务和完整技能合同。进程未知退出、启动超时或取消时必须保留句柄和占用，不得另起新栈覆盖。

部署激活/回退事务、完整 Action 受理以及 W6 正式入口仍待完成。旧 v7 冻结版本保持原样，不包含本批工作区修改。本批没有提交 Git、修改固件或发送实车运动。
