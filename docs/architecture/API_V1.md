# 基础框架API v1

当前为待统一验证的本地接口；不代表运行中服务已经加载。

所有/api/v1接口沿用Bearer口令及同源POST限制。没有自动任务恢复、自动故障清除或任意代码执行接口。

### P1契约增量（源码候选）

- 既有`POST /api/v1/tasks`仍接收原有字段；可选`schema_version`只接受整数1。未知字段、未知建图字段、非有限数、错误类型和不支持的版本会拒绝。提案与结构校验都不等于运动授权。
- `GET /api/v1/status`的`current.lifecycle_contract`是现有状态与结果的只读投影；保留原`state`/`result`。终态未提供自动停车证据时投影为`STOP_UNVERIFIED`；人工停车确认只记录人工事实，不改写自动验收结果。
- 新任务事件保留原`sequence/code/text/unix_s/announcement`，另有`event_contract`：实例、任务、序号、事件代码、阶段、来源、时间、严重性和结果引用。历史事件不自动改写，服务构造期间产生的中断事件实例ID可为null。
- 执行器进度有版本、阶段、任务身份和时间校验；较上次已接收时间更早的进度不能推进状态。无任务身份的旧格式仍标为`legacy_unbound`兼容读取，不是停止证明。任务终态仍只读取结果文件。
- 新建图/寻物执行器在最终结果附当前任务ID；管理器拒绝明确属于其他任务的终态，不能用它证明停车。旧结果缺失ID仍可读并标记`result_identity=legacy_unbound`；有匹配ID标记`matched`，不会回写历史文件。
- 任务已结束但停车证据缺失或为false时，任务与模式切换入口均阻止继续，直到按既有流程人工核对；不把人工确认当成自动停车验收。
- `tools/framework/schema_v1.py`同时提供拟议TaskRequest/SkillRequest/SkillResult/WorldSnapshot/Observation/TaskEvent/SpeechReceipt纯校验器；除既有HTTP请求校验和事件信封外，其他新信封**尚未接入运行入口**。技能参数校验与状态投影不创建Action服务器、不发运动、不决定安全门控。
- `tools/framework/lifecycle.py`分别定义任务、技能、设备状态词汇和转换建议。当前执行器沿用旧行为；投影和转换表不是新的控制器或ROS生命周期实现。
- 结构化停车、地图、照片和目标字段出现矛盾时，按无确认处理；历史缺失照片字段用未知，不伪造未拍或已拍事实。保留旧格式和原始错误。

上述变更写入磁盘不代表当前服务加载；以本批测试和后续正常启动结果为准。

| 接口 | 用途 |
| --- | --- |
| GET runtime | 本服务组件及外部进程；不等于设备就绪 |
| POST runtime/mode `{mode}` | standby/maintenance/mapping/localization/search，仅准备或关闭服务 |
| POST preflight `{task}` | 新鲜只读就绪检查 |
| GET system | 内存/磁盘/温度，无电量估算 |
| GET world | 所选环境、最近定位检查和任务信息；过期字段显式标记 |
| GET skills | 支持技能及目标类别 |
| POST plan `{action,target}` | 返回白名单计划提案，绝不自动执行 |
| POST tasks | 明确确认后提交一个任务 |
| POST cancel `{task_id}` | 请求取消指定任务，停车确认异步完成 |
| GET announcements | 有序待播报文字与播报状态；当前默认关闭，是否启用取决于已加载的语音策略 |
| POST environment/use-completed-map `{task_id,same_pose_confirmed:true}` | 仅当前已保存且停止确认的建图结果，选择其地图并启动暂停定位 |
| GET world/places | 读取用户命名位置，不参与盲搜 |
| POST world/places `{name,position_confirmed:true}` | 静止、已知地图、新鲜实测位姿下保存地点；不覆盖同地图同名记录 |

示例任务：
```
{"task":"find_object","target":"apple","allow_motion":true,"request_id":"unique-request-id"}
```
同一request_id只能重试相同任务参数，不能替换目标。原find_bottle保持兼容。恢复任务使用原记录目标、原任务出发点、同地图校验，不能通过请求任意改返航点。

失败类别包含STOP_UNVERIFIED、BASE_FAULT、CANCELLED、VISION_UNAVAILABLE、LOCALIZATION_OR_MAP、SAFETY_GATE、RETURN_FAILED、CAPTURE_FAILED、TASK_FAILED，以及MAP_SAVE_FAILED、MAP_PARTIAL、RETURN_INCOMPLETE、CAPTURE_UNCONFIRMED、TARGET_NOT_CONFIRMED。分类用于说明，不授权返航或绕过门控。

ROS长动作仍使用现有Nav2 Action；新基础层暂用版本化JSON API包装任务，未重复实现第二套ROS运动控制器。未来ROS Action适配器或模型适配器必须复用任务管理器，不能直接向底盘发布速度。

### 地图库
- GET `/api/v1/maps`：每轮最新保存地图列表，ID为保存记录路径摘要。
- GET `/api/v1/maps/preview?id=...`：认证后返回缩略PNG，按需读取。
- POST `/api/v1/environment/select-map`：`map_id`、`initial_pose:[x,y,yaw_rad]`、`pose_confirmed:true`。要求无活动任务、停车已确认、运行服务已待机且无外部机器人进程；校验地图文件后只生成新配置，不启动节点或行驶。

### 就绪与诊断
- GET `/api/v1/runtime` 增加 `readiness` 展示状态；不授权运动。
- POST `/api/v1/runtime/check` `{}`：空闲时按当前模式执行只读检查；任务进行中拒绝。
- GET `/api/v1/diagnostic-report`：认证访问，返回当前状态、资源、最近检查及100条事件，不提交运动。

### 待验证：提交核对与策略
- GET `/api/v1/requests/status?id=请求编号`：认证只读查询，返回accepted/task_id；从不重放任务。与任务提交共用锁，避免读到尚未结束的提交中间状态。
- GET `/api/v1/policy`：服务已加载的策略及指纹，只读，不修改配置。

### 待验证：地图标签与数据占用
- POST `/api/v1/maps/annotations`：`map_id`、`label`、`note`、`favorite`；只修改独立标签文件，拒绝其他字段。
- GET `/api/v1/maps`：增加label/note/favorite，常用优先，随后时间倒序。
- GET `/api/v1/storage`：认证后按需目录统计，缓存60秒，complete=false时数值仅为下限；无删除能力。

### 待验证：基础契约
- `/skills` 增加contract：明确现用HTTP/进程适配、取消后确认停车、无自动重试，ROS2 Action服务器尚未实现。
- `/world` 增加loaded_map/map_identity_matches/measured_pose/pose_age_s/localization_quality；实测位姿最长2秒有效，身份核对不是定位精度证明。
- 新任务结果增加result_schema_version、capabilities_result、版本化failure；不改动历史证据文件。
- `/runtime/mode` 接受maintenance，只读维护，不启动标定或运动。

### 待验证：取消与中断事实

任务摘要lifecycle分别提供cancel_requested、cancel_requested_unix_s、executor_finished_unix_s、interrupted_unix_s、interruption_reason、operator_stop_ack及时间、automatic_stop_verified。
取消请求不是停车证据；人工确认不是自动验收。取消信号失败返回冲突并记录cancel_delivery_failed，不自动清故障或重启。
执行器最终JSON必须为对象，停车/返航等字段若存在必须为真正布尔值；格式无效时保留原文件，将自动停车标记为未确认。

### 数据时间诊断（2026-10-30续做，未验证）
就绪结果telemetry增加samples/sample_span_s/received_hz/max_receive_gap_s/last_source_stamp_ns/source_age_s、消息到接收延迟及重复/回退计数。tf_diagnostic记录失败异常类别与细节。received_hz是短窗口接收速率；latency_is_network_only=false，不能作为单独网络时延。

### 2026-10-30 设备观测摘要（源码已写入，待验证/部署）

`GET /api/v1/world` 新增 `sensor_health`，包含state/scan/wheels/camera/battery。
每项独立给出receipt_state、receive_age_s、source_state、source_age_s和原探针诊断。
`recent`仅说明最近检查的接收证据尚新鲜，`stale`表示证据过期，`unavailable`表示没有可用证据；均不是控制授权。
源时间戳在检查时超前标记为future_at_check，不因后续时间流逝而掩盖。该接口不会启动传感器或更新探针。
`motion_permission`始终false；实际任务仍由现有就绪检查与运行安全门控决定。

请求记录configuration升级schema_version=2：file_sha256扩大到框架/任务/运行管理源码，file_read_errors显式记录缺项；selected_environment仅记录所选配置文件身份，不证明运行中地图一致。source_scope标明磁盘文件与运行进程版本可能不同。
技能目录新增required_mode、interface、cancellation及依赖描述；不提供任意代码执行，也不宣称已实现ROS Action服务器。

### 服务实例与反馈生命周期（2026-10-30，待验证/部署）

`GET /api/v1/runtime`新增`service_identity`，诊断报告中的runtime也包含该字段。
含instance_id、pid、started_unix_s、启动文件摘要、changed_files及读失败记录。comparison为unchanged/changed/incomplete，比较最多每10秒更新。范围仅为网页任务服务的启动文件，不是运行字节码或所有ROS子进程的版本保证。不会自动重启。

任务事件announcement增加task_id、task_state、source=task_event、cancel_is_stop_proof=false；文字与任务事件一致。反馈队列在收到finished/interrupted事件后丢弃同任务未消费旧反馈，仍保留任务事件日志。audio_enabled保持false，未新增TTS。

任务请求回执另存service_instance（网页服务ID、启动时间、范围），与configuration中的提交时磁盘指纹分开。非网页直接调用Manager时该字段为null，不推定运行实例身份。

### 状态响应与连接恢复（2026-10-30，未验证/部署）

`GET /api/v1/status`增加service_instance_id与observed_unix_s；任务状态仍由Manager提供。服务实例变化不等于车辆已停车。
网页根据最近status响应的浏览器单调计时判断5秒显示有效期；这是界面缓存规则，不改变底盘停车超时或传感器门控。事件接口可独立失败，不用历史事件代替实时状态。恢复连接不恢复现场确认、不重放运动请求；录音中途状态上下文变化会作废待确认识别结果。

### 执行器进度（源码候选，未验证）

建图/寻物status.json共用进度信封，包含producer、task_id、evidence_kind=progress_only。任务管理器传递ROSDEMO_TASK_ID；直接命令行执行不具备该绑定时为null。stop_verified=false说明进度不提供停止证明，实际停车事实仍以校验后的result.json中stopped_verified为准。

GET status的current在执行器运行期间附executor_observation，包含valid、reason、age_s、identity和progress_is_stop_proof=false。identity为matched/legacy_unbound/mismatch；明确身份不匹配的进度不采信，旧格式仍以原时间规则兼容。任务结束后此观测为null，显示最终任务结果。

### 配置来源索引（候选，未验证/部署）

`GET /api/v1/configuration/sources`：认证后按需读取固定配置清单，返回分组、路径、sha256、read_error、loading_note。无写入接口，无任意路径参数。editable=false、effective_runtime_parameters_verified=false。此接口不读访问口令，不获取ROS实时参数，不替代任务配置快照。

### 近期任务统计

`GET /api/v1/task-metrics`为认证只读接口，读取当前任务及最近20份历史记录并按ID去重；活动任务不进入终态分母。by_outcome按统一结果契约分类，facts对返航和自动停车分别统计true/false/unknown；人工确认不会替换自动停车结果。

统计不是全生命周期总数，不是跨版本成功率评估，不参与导航、恢复或安全决策。网页历史任务区按需查询，不增加常驻采样。

### 请求接受与执行器启动

请求在spawn之前先保存身份及启动意图。`requests/status.accepted=true`仅说明管理器已保留请求，不等于任务执行成功或车辆已经运动。current.launch_state记录intent_saved_before_spawn、spawn_returned或spawn_failed；执行器启动失败保留interrupted状态和请求ID，不自动重试。

重启时未结束任务仍转为interrupted。重复提交同一ID返回原任务，不再spawn；使用新ID也不能绕过未核对的中断状态。停车确认仍使用原现场确认与进程占用检查，不由launch_state推定。

### 损坏状态维护与资源趋势

manager.json无法解析或结构不合法时，status返回maintenance_required=true及recovery_error；网页服务仍提供认证只读接口，所有POST返回409。不会自动重建空白状态、删除原文件或启动设备；人工停车确认也不能绕过记录修复。

system新增trend：页面查询驱动，每30秒最多记录一次、容量120，仅存内存，重启清空；数据缺口不插值，不参与安全决策。runtime.components中的launch_receipt指向启动证据文件，不代表实际ROS参数已核验。

执行器error_detail当前仅已接入拍照失败，字段code/reason/module稳定；最终停车未确认仍优先STOP_UNVERIFIED。其他旧错误仍保留文本适配，不能宣称全链路已结构化。
