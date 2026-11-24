# P0：交付基线与缺陷清单

本目录的 `baseline_manifest.json` 在P1源码修改前生成，包含本机磁盘配置/源码摘要、依赖包版本、语音模型配置、Git HEAD及工作区状态。目录和模型文件不等于运行中进程实际加载的版本；固件未查询，版本记为未知。本基线没有打开设备、连接串口或下发运动。

## 可复用入口

| 功能 | 当前源码入口 | 说明 |
|---|---|---|
| 任务网页与设备模式 | `tools/runtime.sh`、`tools/runtime/manager.py`、`tools/tasks/server.py` | 拥有自身进程；准备模式不等于运动授权 |
| 任务管理 | `tools/tasks/task_manager.py` | HTTP与进程适配；未提供逐技能ROS Action服务器 |
| 建图 | `tools/room_mapping.sh`、`tools/tasks/mapping_adapter.py`、`src/rosdemo_exploration/` | 具备新图保存及返航链路，部分地图与完整探索分开记录 |
| 定位和导航 | `src/rosdemo_localization/`、`src/rosdemo_navigation/` | 启动后需检查实际TF、地图与设备状态 |
| 寻物和相机 | `tools/object_search.sh`、`tools/camera/run_object_search.py` | 默认盲搜、候选复看、确认拍照与返航；点云避障关闭 |
| 语音输入 | `tools/voice.sh`、`tools/voice/recognize.py` | SenseVoice固定6秒录音，提案需确认 |
| 语音输出 | `tools/voice_output.sh`、`tools/tasks/speech_output.py` | 软件可选、本地TTS、默认关闭；实体扬声器未验收 |
| 现场操作 | `docs/ROBOT_OPERATIONS.md`、`docs/architecture/FRAMEWORK_CURRENT.md` | 用户入口与当前条件，源码更改不等于服务已重启 |

## 有出处的既有证据

- 建图保存、重载和静止定位：`docs/acceptance/FOUNDATION_STATIC_20261030.md` 与任务会话记录。该记录不证明本次P1修改后的建图实车通过。
- 寻物与返航：`docs/acceptance/SEARCH_LIVE_20261101.md` 记录一次识别拍照后返航故障、重启后的单次返航及重新盲搜成功；`docs/acceptance/FOUNDATION_SIX_IMPROVEMENTS_20261101.md`记录另一轮现场结果。一次成功不排除间歇故障。
- 相机启动与静止联合观察：`docs/acceptance/POST_VISION_REVIEW_20261101.md`、`docs/acceptance/STATIC_VISION_REVIEW_20261101.md`。
- 语音输入和TTS：`tools/voice/README.md`、`docs/progress/SPEECH_OUTPUT_20261101.md`；后者的虚拟设备结果不等于实体扬声器可听。
- 未列出的实车结果应先查找原始任务记录；未找到证据前标记未核对，不从用户对话或其他版本推断通过。

## 已知问题及阻塞条件

| 编号 | 现状/证据 | 对本轮与后续的影响 |
|---|---|---|
| D01 | 返航转向时第一路轮反馈近零，随后HEALTH_MANAGER锁存；子原因未知，见 `docs/acceptance/SEARCH_LIVE_20261101.md` | 本轮软件可继续；故障若复现须停止移动验收，不能自动清除或声称根因已修复 |
| D02 | 个别相机启动MIPI提示；部分观察窗口出现scan/odom接收间隔偏长，因果未定，见 `docs/acceptance/POST_VISION_REVIEW_20261101.md` | 本轮无需改传输策略；寻物实车验收前复核真实数据及门控 |
| D03 | PC/Jetson时钟、TF及网络延迟可能影响观察；旧记录不证明当前时间同步 | 发生漂移或定位错误时阻止受影响的现场验收，分别核对时钟及数据源 |
| D04 | 电池SOC及返航能耗阈值尚未标定，曾发生耗尽 | 不提供自动低电量返航结论；现场实车由操作员确认供电 |
| D05 | 物理扬声器未到；播放与回声未实测 | 不阻塞纯软件验证；声音闭环须硬件到位后验证 |
| D06 | 当前目标观测是本轮有限账本，定位精度未定量评估 | 不声称完整相机覆盖、精确目标地图坐标或泛化能力 |
| D07 | 当前各运动入口并非已经全部迁入统一跨进程所有权；逐技能Action未实现 | 属P2/P3，P1的契约不代表这些能力已经实现 |
| D08 | P1前发现终态缺失停车字段可能不阻止下一任务；同任务较新时间的进度可能被较早但尚未过期的消息覆盖 | P1修正后需离线验证并在部署前静止核对；不能将修复宣称为行驶验收 |

## 当前批次边界

用户授权P0/P1开发与静止条件下验证；不触发设备驱动、运动目标、固件更改、自动清故障、历史数据删除或Git提交。后续P2/P3另按计划执行。本批结果与验证见 `docs/acceptance/P0_P1_CONTRACTS_20261101.md`。
