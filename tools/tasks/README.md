# 任务调度与轻量网页

## 边界

支持map_room和find_bottle任务，复用既有建图、搜索和安全监督器。
不新增速度发布器，不修改固件，不自动清故障，不重复实现导航或识别。
启动网页、刷新页面、GET状态均不会启动机器人。服务只管理它自己启动的任务。
终端和网页搜索共用run_object_search.py中的进程锁；不允许并行搜索。
当前轮的出发点规则、600秒上限、0.15m/s及0.40rad/s上限沿用已有脚本。
返航朝向约11.8度超门槛这一待办未在此改动中调整。

## 操作

Jetson终端启动服务（保持终端）：
```bash
bash ~/rosdemo_jetson_ws/tools/task_web.sh
```
终端显示完整访问网址（包含访问口令）；复制到PC浏览器。若需要重新查看：
```bash
bash ~/rosdemo_jetson_ws/tools/task_web.sh url
```
端口8083，只在可信局域网使用，不对公网开放。默认HTTP，口令不经过URL查询参数，
浏览器取片段后移入当前标签页sessionStorage，API使用Authorization头。
关闭网页不取消任务；关闭服务会对所属搜索发送中止请求并等待最多8秒，
未确认结束则记录未知状态。程序崩溃/断电后不自动恢复任务。

视觉、定位导航仍使用已有Jetson命令（各一份，已运行就不重复）：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh vision
bash ~/rosdemo_jetson_ws/tools/object_search.sh stack
```
分别在独立终端运行。PC用原来的RViz确认地图、激光和实际位置对齐。
然后在网页确认现场条件，点击“开始找瓶子”。不必再开搜索终端。
“取消任务并停车”只取消当前网页所属任务，需要等待结果中四轮停止确认。
网络断开时不能把网页取消当成急停；现场急停仍独立。
如果搜索由原CLI命令发起，请用其Ctrl+C或object_search.sh stop停止，网页
不会冒充已接管该任务。

网页每秒轮询文字状态和任务事件，不嵌入点云，不重复识别/视频编码。
相机预览链接复用8082；照片仅点击时下载，刷新状态不重复下载照片。
无结果文件时显示未知，不把进程退出等同于物理停车。
重启遗留任务或停车未知会阻止新任务，只有确认原搜索进程退出且现场停车后
才能通过网页“现场已确认停车”解除占用。此动作不清除底盘故障，不修改旧结果。

## 给后续语音、扬声器的稳定接口

JSON API版本为v1，除首页外都需要 `Authorization: Bearer <access_token>`。
访问口令位于~/rosdemo_tasks/access_token（仅用户可读）。语音模块不需浏览器，
但不能将任意识别文本作为shell命令执行，也不得自动确认现场条件。

- `GET /api/v1/status`：当前任务ID、阶段、结果、最后事件序号。
- `POST /api/v1/tasks`：`{"task":"find_bottle","allow_motion":true,"request_id":"调用方生成的唯一ID"}`。
  request_id防重复执行；重复同ID返回原任务，不再启动。不同ID遇活动任务返回409。
- `POST /api/v1/cancel`：`{"task_id":"准确任务ID"}`。响应是取消请求状态，不是停车承诺。
- `GET /api/v1/events?after=序号`：最多保留当前服务内最近200条状态事件。
  `schema_version, sequence, task_id, code, text, unix_s`；扬声器按sequence去重播报，
  只播报新事件，不反复播报状态轮询结果。服务重启不回放全部旧事件。
- `GET /api/v1/photo`：当前任务确认照片；没有照片返回404，不回退展示历史瓶子。
- `POST /api/v1/acknowledge-stop`：`{"task_id":"准确任务ID","stopped_confirmed":true}`，
  仅供现场人员解除重启后的占用，不可由语音识别结果自动触发。

状态：preparing、searching、stopping_candidate、observing、capturing、returning、
cancelling、finished、interrupted。finished还需看outcome.code，不能当成成功。
成功仅在照片、返航与四轮停止均被原任务确认后报告。error/raw结果原样保留。
事件接口是播报预留，中文语音模型已安装；无需额外麦克风驱动，尚未播放声音。

## 数据

~/rosdemo_tasks/manager.json 保存调度元数据与幂等ID；events.jsonl是独立审计记录；
每个任务的stdout/stderr保存为任务ID.log。照片与任务原记录仍在~/rosdemo_photos。
调度历史只用于状态、去重和结果展示，不作为搜索路线或瓶子位置的输入。

## 测试

一次整体验证61项中60项直接通过，一个旧返航错误文本断言已更新，随后所属
8项定向复测通过。新调度9项、HTTP接口1项均通过；HTTP测试只提交非法任务请求，
未启动ROS运动任务。Python/Bash与网页JavaScript语法检查完成。
网页开始/取消的实车行为尚未验收，本轮不发实车任务。

## 中文语音入口（2026-10-28）

网页现提供XVF3800短句录音和确认按钮；详情见../voice/README.md。
POST /api/v1/voice/listen仅返回识别提案，不自动调用start/cancel。
用户确认后才使用原任务接口。GET /api/v1/voice/info只查询配置。
不增加视频、持续监听或TTS进程。

## 建图任务与每分钟进度（2026-10-28）

新增map_room任务，默认关门限定整房，也可网页选择矩形前/左/右范围。
POST tasks示例：
`{"task":"map_room","allow_motion":true,"new_map_confirmed":true,"request_id":"唯一ID","mapping":{"mode":"room"}}`
矩形用mode=rectangle及forward/left/right，单位米。旧地图保留，新建独立会话。
建图任务自行启动所需底盘、雷达、SLAM、导航；开始前需正常关闭旧定位/导航栈。
不会自动杀死其他任务或绕过重复底盘保护。旧程序的安全边界、600秒探索上限、
180秒返航预算保持；适配器另设16分钟总看护时限，超时请求停止而非重试。

正在运行时，每60秒产生progress事件；阶段改变立即产生一次事件。
缺少新鲜状态时提示状态未更新，不假称仍在正常建图。扬声器未连接，当前只显示文字。
最终分开核对地图保存、mapping_complete、return_state、四轮停止；部分地图或返航
失败不会播报“建图完成”。取消使用原finish服务，等待停车与地图保存，失败则报告
未知并终止所属进程，不把退出当作停车。

语音新增“开始建图”“去建图”，需网页复述确认。尚未实现持续唤醒、免确认语音
停止、实际TTS播放、独立“返回起点”任务。

**地图衔接**：新图通过下方prepare-map入口显式准备；不自动覆写定位，不读取历史瓶子位置。

验证：本轮14项调度/HTTP/建图适配策略离线测试通过；rosdemo_auto_mapping本机
编译通过，Bash/Python/网页JS语法通过。不启动车辆，不录音，不播放声音。

## 收尾更新：新地图到搜索（2026-10-28）

支持map_room/find_bottle；中文模型已安装；新图采用显式准备入口。
以下命令均在 **Jetson** 执行，准备命令只写配置，不启动ROS或车辆。

建图完成后，车体从保存时起没有移动，使用该轮的 `latest_saved.json`：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh prepare-map \
  --saved /home/jetson/rosdemo_room_sessions/本轮会话名/latest_saved.json --same-pose
```
若搬动过，改为 `--initial-pose X Y YAW`，单位米/弧度，仅是定位初值，不能当成位置证明。
选择具体会话，禁止将历史目标或最后看到瓶子的位置用作搜索输入。
准备前核验pgm/yaml/posegraph/data四份文件的SHA256，配置保存在
`~/rosdemo_tasks/search_environments/`。整房模式使用已知自由格的外接矩形作为
监督边界，规划仍仅使用留有净距的已知自由空间；不会将未知区域视为空地。
矩形模式保持原范围。现版本拒绝非原点轴对齐地图，不擅自旋转边界。

正常关闭旧建图/定位栈后：
```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh stack
```
该命令启动暂停状态的定位导航。PC在RViz确认实际位置、朝向、地图和激光对齐；
相机仍用 `object_search.sh vision` 单独启动。之后才从网页或语音确认发起搜索。
stack/search都会再次校验地图；搜索还读取实际SLAM的map_file_name和mode，
拒绝对着旧定位栈在新地图发目标。每次规划从当前TF出发，不使用历史瓶子记录。
未执行prepare-map时保留原有已验收地图流程。

取消建图仅在收到自己会话的状态后调用finish，不向未知旧会话发送停止请求。
退出异常不能报告成功；子进程未退出则停车为未知。网页重试复用请求ID。
搜索活动阶段每5秒更新状态，每分钟进度事件只在新鲜状态下复述。
语音仍为“点按录音→白名单识别→确认任务”，没有持续唤醒、实际TTS或独立返航指令。
扬声器未到，播报事件可以验收，声音播放须装好扬声器后再接入；不得宣称音频端到端完成。

## 2026-10-29 状态提示收尾

同一阶段的文字变化也立即记录；每60秒汇报当前阶段。状态超过15秒未更新时，
网页显示状态过期并产生一次status_stale事件；恢复后发status_recovered。未来异常时间戳不算新鲜。
取消后维持等待停车提示，进程退出码非零不能因旧结果字段而显示成功。
语音按钮更新为“开始说话”：句末停顿约0.8秒自动结束，最长6秒。
当前只生成文字事件，扬声器播报尚未部署。服务启动不启动录音或机器人任务。

### 就绪与恢复（2026-10-29）
网页提供“检查搜索就绪”，正式提交前也会再检查。未就绪时列出原因，不提交运动任务。
失败且停止已确认的搜索可选择“从当前位置重新搜索”或“只返回上次出发点”，须重新核对RViz定位及现场条件。恢复需要上一任务的地图身份和出发点证据，不读取历史目标位置，也不会清故障。地图更换或记录缺失则拒绝恢复。
拍照最多等12秒合格帧；仅无合格帧、同时定位/识别/安全正常时以“照片未确认”返航。其他故障继续保护停车。
当前事件与历史任务分开显示；历史失败不改写为成功。详细验证见 `docs/acceptance/TASK_RECOVERY_20261029.md`。
