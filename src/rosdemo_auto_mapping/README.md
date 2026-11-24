# 陌生房间自动建图

固定操作入口：工作空间 [AUTO_MAPPING_QUICKSTART.md](../../docs/AUTO_MAPPING_QUICKSTART.md)。下文保留各版本历史记录。

P2 候选版中，常用 `run ... --real` 改由任务管理器后台执行，终端退出不会停止任务；需先启动网页管理器，用网页或统一任务接口取消并核对停车。下文涉及前台日志、Ctrl+C 和独立服务调用的说明属于旧维护方式，不能与管理器并行。

默认探索关门限定的整间房，另支持可调矩形。任务模块只负责前沿目标、完成判定、返航及保存；复用既有底盘、EKF、SLAM、Nav2和安全监督，不接入摄像头，不修改或烧录STM32。速度上限维持直线0.15m/s、转向0.40rad/s。

## 启动、完成和返航

`run`一条命令排队启动：传感器、TF、底盘门控、代价地图就绪，收到至少3个不同时间戳的地图观测，且四轮连续1秒为零后，自动选路。不再要求另开终端执行start。初始化期间终端会显示当前等待原因；60秒仍未就绪则报错，启用后30秒仍没有安全起步或轮子运动则保存部分结果，不在起点无解释地等待数分钟。初始化需要实际观测，不承诺上电瞬间运动。

昨天起点等待还包含首次地图未知空格、角点边界重复内缩、输入超时的开发排查和人工确认，不能视为正常建图的固定等待。模块继续在静止时每秒积累一帧真实扫描；不把未知格填成空闲，不放宽车体净空或输入超时。

默认**探索最多10分钟，另给返航最多3分钟**。探索提前完成就提前返回，不固定跑满10分钟。初始化与停车保存另需时间，因此这不是绝对13分钟的墙钟关机保证。大房间或持续行人阻挡可增加探索上限，时间到仍未完成会标记PARTIAL。

完成条件为：输入健康、起点所在空闲区安全、存在已知地图、无显著可探索前沿、无未解决失败目标，并持续12秒面积稳定。墙后、柜后、窄缝和雷达不可见区域不承诺100%覆盖。连续15秒没有可用探索目标或单目标超过进展时限等情况按部分完成处理，并在启用返航时保存后返回起点。15秒是无目标等待阈值，按下一次前沿分析结果触发；停车确认、地图保存、返航规划和实际行驶另需时间。已有会话保留启动时配置，新默认值在下次新建任务时生效。

正常完成或探索到时后：取消探索 → 确认停车 → 保存一次 → 检查健康与返航路径 → 返回记录的原始位置及原朝向 → 核对位置/朝向和连续1秒四轮零速 → 再次保存。返航使用当前地图规划和实时避障，不倒放历史速度；故障时停车保存，不自动清故障或重新校准。

## Jetson端：固定启动命令

先退出旧机器人栈和PC遥控，小车放稳、设备接好，并在现场看护。以下`--real`命令允许真实运动，**run在输入就绪后会自行行驶**；本次软件交付并未执行这些命令。

整间房（关门限定，名字省略时自动按时间生成）：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --mode room --real
```

起点为用户坐标(0,0)，前方6m、右方9m的矩形：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --right 9 --real
```

修改`--forward`和`--right`即可改变范围，两者同时填写，单位米。用户X向初始车头右方、Y向前方，四角为(0,0)、(0,6)、(9,6)、(9,0)；内部ROS坐标保持+x向前、+y向左，范围是[0,6,-9,0]。范围固定在新建地图的起始方向，不随车头转动。雷达可以画到框外，矩形限制的是运动而非裁剪地图图片。

角点起步需要起点后方/左方最多各45cm的局部进入空地；不能紧贴实体墙角。进入正式内区后关闭该例外，返航时仅重新开放同一局部区域。先到内侧过渡点（默认ROS约0.4875,-0.4875m），再回原起点、原朝向，两段路径均检查；其他边界不放宽，目标被占用就等待/重试或报告失败。高级中心框可用`--bounds -3 3 -3 3`，表示起点前后左右各3m，要求起点安全地位于内部。

若要先在PC看图再手动开始，用`launch`代替`run`，随后在另一Jetson终端执行start：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh launch --forward 6 --right 9 --real
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh start
```

去掉`--real`仅隔离预览，没有底盘速度出口。新会话使用新名称/时间戳与新图，不自动读旧地图，不覆盖历史文件。启动终端须保留到保存结束；然后Ctrl+C正常退出，使录制收尾，再关机。

## Jetson端：运行中控制

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh status
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh pause
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh start
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh return-home
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh finish
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh saved
```

- `status`显示状态和等待/停止原因。
- `pause`取消运动、停车保存，可用start继续；排队启动时pause直接取消自动启动。
- `return-home`明确要求提前结束探索，停车保存后沿检查过的路径返航；它会让车运动。
- `finish`立即终止并停车保存部分结果，**不追加返航运动**。紧急情况使用现场急停，不能依赖CLI通信。
- 最终DONE/PARTIAL/FAULT后重新任务需启动新会话；不要重复启动底盘或另开目标来源。

常用配置在`src/rosdemo_auto_mapping/config/room.yaml`，每次复制进会话以便追溯：

| 参数 | 默认值 | 含义 |
|---|---:|---|
| max_duration_s | 600 | 探索上限；CLI可用`--minutes 15`改为15分钟 |
| return_timeout_s | 180 | 返航上限，独立计时 |
| auto_return_to_start | true | 完成/到时后自动返航；`--no-return`可关闭 |
| completion_stable_s | 12 | 无前沿且地图稳定的确认窗口 |
| startup_timeout_s | 60 | 等待输入就绪上限 |
| startup_motion_timeout_s | 30 | 启用后无起步运动的上限 |
| checkpoint_interval_s | 180 | 周期停车保存检查点，探索时钟不重置 |
| return_xy_tolerance_m | 0.15 | 返航定位核对容差，不代表实物精度承诺 |
| return_yaw_tolerance_rad | 0.20 | 原朝向核对容差，约11.5° |

`resolution_m: 0.05`是5cm栅格，不是房间长宽。`safety_extent_m: 50`是有限应急包络，不是应探索到100×100m。百万栅格或可用磁盘低于1GB会停止并尽力保存。速度、输入时效、碰撞监控和底盘安全门控保留，近障碍和目标时会减速。

## 只加载已保存地图定位（0.2.2）

与新建图、续建分开。**Jetson端**，确认停机后车体位置/朝向未变，先退出其他机器人会话和遥控：

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh localize --same-pose
```

默认读取`~/rosdemo_checkpoints/latest_room_mapping.json`，先核对四个地图文件hash。只启动定位、底盘/EKF与雷达，底盘速度输入隔离到无发布者的话题；没有Nav2、探索器或运动目标。PC仍可用下文同一RViz命令。定位记录单独保存到`~/rosdemo_room_sessions/localization_runs/`，不覆盖建图目录或地图。Ctrl+C退出定位终端并等待录制收尾，再启动新的run/launch，不能两份同时运行。

可用`--saved /绝对路径/latest_saved.json`显式选择本模块保存的地图。搬动过时不能用same-pose，需用`--initial-pose x y yaw`（ROS地图坐标，米/弧度）并在PC确认定位；仍不行驶，不承诺在未知位置自动全局找回。localize模式没有start/pause/return-home建图任务服务。

本轮保存图已通过一次独立启动的60秒原位静止定位及PC对齐验收：最大定位估计偏移约5.8mm、航向波动约0.09°，不是外部测量精度认证。重载后运动和搬动后定位仍需分别验收。[重载记录](../../docs/ROOM_SAVED_LOCALIZATION_ACCEPTANCE_2026-10-26.md)。

## PC桌面本地终端：只开RViz

不是Jetson终端，也不是SSH进去的终端。配置先复制一次：

```bash
mkdir -p ~/rosdemo_rviz
scp jetson@192.168.43.3:/home/jetson/rosdemo_jetson_ws/src/rosdemo_auto_mapping/rviz/room_mapping.rviz ~/rosdemo_rviz/
```

以后固定执行：

```bash
source /opt/ros/humble/setup.bash
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
rviz2 -d ~/rosdemo_rviz/room_mapping.rviz
```

只开一份RViz，不另启底盘/EKF/模型发布器，不点击其他导航目标。Jetson不参与图形显示。

## 结果与恢复

文件在`~/rosdemo_room_sessions/名字/`：实际room/mapper/nav2配置、软件版本/哈希、runtime.log、events.jsonl、result.json、rosbag，以及`.yaml/.pgm`栅格图和`.posegraph/.data`续建数据。`latest_saved.json`含原始起点、停车估计、文件校验值；独立指针为`~/rosdemo_checkpoints/latest_room_mapping.json`，不替换旧robot检查点。

结果分别记录`mapping_complete`、`mapping_finish_reason`、`return_state`和`return_reason`：

- DONE：建图完成，且启用的返航已验证成功、保存完成。
- PARTIAL：未完成/到时，或建图已完成但返航受阻/超时；看两个独立字段区分。
- FAULT：传感器、底盘、停车核对或保存故障；不会硬闯返航。

返航前保存的地图即使建图完成也先标PARTIAL/PENDING；最终保存才更新返航结果。保存成功不等于独立重载定位验收通过，后者继续单列。

续建需显式指定原保存元数据，保留原始起点，不能把续建启动位置当成新家。停机后未移动才能用same-pose；搬动过需提供地图中的实际初值，使用暂停的launch并在PC确认定位后再start，禁止changed-pose直接自动行驶。旧会话配置可能带旧时间/关闭返航，续建时留意实际room.yaml。

例如续建一个9×6m保存会话，先将room_saved_session改为实际保存的会话名。**仅在车体自保存后未移动时**，用新版默认参数且保持相同范围：

```bash
room_saved_session=实际保存的会话名
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh launch --forward 6 --right 9 \
  --resume "$HOME/rosdemo_room_sessions/${room_saved_session}/latest_saved.json" \
  --same-pose --real
```

中断返航的保存结果会恢复返航阶段，仍回原始家位置；不会先重新探索。恢复前需核对上次故障已解决，程序不会自动解锁。去另一房间必须新建地图。

## 固定桌腿附近的规划留距（0.2.1）

2026-10-26实车发现：旧规划按约22.5cm车体半径检查，而独立碰撞停车框前方30cm、侧方23cm更大，桌腿可进入停车框后使所有方向速度归零。新会话增加`obstacle_clearance_m: 0.45`，候选/整条路径对障碍和未知格至少留45cm加栅格裕量；全局规划代价地图使用50cm规划半径和70cm膨胀，使Navfn实际绕行，而非规划后反复拒绝同一路径。

这是全局规划的额外留距；实车模型、局部代价地图车体轮廓、碰撞停车框、速度/底盘门控均保留原值。矩形边界仍按实际车体与余量限制，不把50cm虚拟规划圆当成实际车体尺寸。较窄通道可能报告不可达，不自动缩小留距硬闯。

已进入停车框内时，本模块不会自动关闭保护脱困，需要现场在动力关闭、软件停止后移出近障碍区。新起点与桌腿等最好留至少60cm。已完成40项检查及真实Humble规划器隔离绕桌腿检查；修正后已完成一次9×6m实车建图及自动返航，用户确认运动/停车/显示正常、无碰撞；原位独立重载静止验收已通过，动态行人场景待验收。详见[本轮现场记录](../../docs/ROOM_AUTOMAPPING_FRESH_RUN_2026-10-26.md)。

## 验收边界与后续解耦

0.2.1已通过40项单元/配置检查、真实规划器桌腿绕行及角点禁行/控制器检查，并完成一次9×6m实车任务：约101.4秒达到建图完成条件，返航核对约61.7秒，最终保存约168.5秒；状态DONE，用户确认返航/停车/显示正常、无碰撞。**本轮范围建图和返航通过；0.2.2又通过独立原位静止重载定位，整间陌生房间、行人穿行、重载后运动及搬动后定位尚未验收**。昨日地图已按用户要求删除，历史报告不改写。详见[软件记录](../../docs/ROOM_AUTOMAPPING_OPERATION_2026-10-26.md)及[现场验收](../../docs/ROOM_AUTOMAPPING_FRESH_RUN_2026-10-26.md)。

行人经过由实时激光障碍层、重规划、碰撞停车区和独立时效门控处理；持续堵路可等待或结束部分结果。2D雷达不能保证看见玻璃、低矮/悬空物和落差，动态穿行仍需实测。后续相机/识别只消费地图、TF和导航接口，不加入此模块；任务目标来源须互斥。

录制中只订阅ROS诊断，不能直接SQLite查询正在写入的db3。模块仅自身会话使用Fast DDS异步发布候选，不修改旧栈全局配置；不自动清故障、不重校准、不修改固件。

0.2.2还修正正常退出时重复Shutdown的回调；意外进程退出仍停止整栈。45项检查及隔离真实ROS正常/意外退出测试通过，本轮真实定位会话正常退出码为0。

2026-10-26针对Nav2启动服务响应超时增加发现稳定等待：只请求一次生命周期启动，
确认5个节点active；失败35秒内报错并退出整栈。原任务60秒输入门控保留。
隔离真实Nav2连续3次启动及配置失败退出已验证，不通过自动清锁或重启运动绕过。
尚未执行此次修正后的实车自动建图，见
[启动排查记录](../../docs/NAV2_STARTUP_REVIEW_2026-10-26.md)。

## 0.2.4：避免反复到达同一个视点

跳过当前已满足Nav2到达容差的候选，记住成功到达的实际分段视点；位置或朝向明显不同仍可探索。访问记录随检查点保存和续建恢复，不计为失败，也不消除原始未知前沿的完成门控。原地重复目标问题的一轮离线复核通过，未追加实车运动。见[排查记录](../../docs/ROOM_FRONTIER_REPEAT_FIX_2026-10-26.md)。

工作约定：后续离线验证每次仅跑一轮。

## 0.2.5：初次启用前确认输入稳定

自动run在原就绪条件之外增加连续3秒健康输入窗口（startup_ready_stable_s），任一输入失效便重新计时；总等待仍60秒。运行中的0.5秒odom等门控未变，不自动恢复运动。针对Nav2初始化附近EKF短时延迟导致刚启用就FAULT的本次记录，编译和一轮51项检查通过，实车尚待用户从零重启。[排查记录](../../docs/ROOM_STARTUP_INPUT_REVIEW_2026-10-26.md)。

## 0.2.6：起点左侧可选范围

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

表示初始车头前6m、左1m、右9m，6×10m矩形；ROS范围[0,6,-9,1]，--left默认0。起点后方保留原局部45cm进出补丁，不形成整条后方通道。约束探索行驶，雷达和SLAM仍可显示边界外的物体。一轮55项检查通过，实车任务待用户启动。[记录](../../docs/DOOR_RECTANGLE_RESTART_2026-10-26.md)。


## 0.2.7：被访问点不再遮蔽整条前沿

先在同一前沿内排除已访问和已到达的视点，再选择其他安全位置。
默认frontier_max_standoff_m=1.50m；原0.8m观察带不可用时才扩展，
新增已知自由格视线检查。45cm障碍留距、完整路径/边界检查和完成判定不变。
本轮保存地图的3处剩余前沿均生成新视点，真实Nav2规划和独立路径检查通过，
58项检查通过。配套navigation 0.1.3的退出失败修正后专项通过。
上述均为软件验证，未追加实车；原room_20261026_152914仍为PARTIAL并返航成功。
[改进及失败/补查记录](../../docs/FRONTIER_EXIT_IMPROVEMENTS_2026-10-26.md)。


## 0.2.8：Ctrl+C后继续保存收尾日志

建图/定位的tee使用-i忽略自身SIGINT，保留ROS生产者关停输出直到管道关闭，
不影响ROS节点接收终端Ctrl+C。只变日志管道，不改导航或安全参数。
本机编译和一次隔离信号检查通过，未为此重跑实车。

0.2.7已在room_20261026_160800完成约290.5秒实车任务，DONE/返航成功，
用户确认正常无碰撞且显示对齐；保存map_003并通过独立原位静止重载定位。
本次全栈退出检查因工具仅通知交互式父进程而触发超时升级，不能记为通过；
新日志修正后的真实退出仍待确认。[分项验收报告](../../docs/DOOR_RECTANGLE_COMPLETED_ACCEPTANCE_2026-10-26.md)。


## 0.2.9：矩形活动缓冲与替代观察点

用户授权矩形外最多1米活动缓冲。探索前沿与目标仍限定于原矩形，Nav2禁行掩膜、路径检查、运行时中心边界和独立监督包络一致使用扩展边界；规划另保留50厘米余量。障碍、未知栅格和传感器时效检查不变。
失败/冷却中的观察点在每个前沿选择最优点之前排除，允许同一前沿选择其他安全观察点。冷却结束且未耗尽重试的点可重新候选。无目标等待15秒及完整/部分建图区分保留，状态显示返航决策倒计时。
旧配置缺失新增键时按零缓冲解释；恢复任务禁止无意变更边界参数。新默认值仅用于新建任务。
