# 配置读取与覆盖关系

以下为现有入口的实际读取规则，不会在线更改机器人参数。

| 层级 | 来源 | 实际作用 |
|---|---|---|
| 网页策略 | config/robot_policy.json | 网页进程启动时加载；执行器进程启动时分别读取 |
| 用户任务请求 | 目标类别、建图模式与矩形尺寸 | 经过白名单及范围校验后作为执行器参数；不能覆盖安全阈值 |
| 已选地图 | rosdemo_tasks/search_environments/active.txt所指目录 | stack/search优先使用其中environment、home、localization；启动前校验地图文件 |
| 旧入口回退 | latest_localization.txt或latest_room_mapping.json、fixed_search_home.json | 仅没有选中环境目录时使用；不是随意选择最新照片/目标 |
| 定位导航启动 | object_search.sh stack | 显式传入范围、共享策略时限、localization.yaml和nav2_object_search.yaml |
| ROS launch | rosdemo_exploration等启动文件 | 可继续选择包配置并传参数；磁盘默认YAML不一定等于最终参数 |
| 视觉启动 | start_object_vision.sh及下级脚本 | 单独管理相机和识别；D455配置与任务确认策略不是同一配置 |

运行管理器在spawn前保存*.launch.json，记录命令参数、入口/配置SHA256、选中环境身份。日志路径对应的runtime组件会返回launch_receipt。此回执不包含访问口令、任意环境变量或图像。

回执仍不是ROS运行参数dump：install与src可能不同，shell及launch可能覆盖配置，进程也可能在读取前遇到文件变更。因此effective_ros_parameters_verified保持false。后续可静止读取受控节点参数，逐项比对，不能直接把默认文件当成实测值。

当前不迁移所有旧配置、不改变原优先级、不热更新参数。策略修改后必须明确重载相应进程，旧任务保留原配置证据。

现有只读核对入口：`python3 tools/maintenance_report.py`，支持固定清单src/install比较，以及`--receipt`指定启动回执的磁盘变化检查。使用和限制见[维护报告](MAINTENANCE_REPORT.md)。它仍不替代ROS运行参数采集。

运行参数固定清单采集已提供：见[RUNTIME_PARAMETER_AUDIT.md](RUNTIME_PARAMETER_AUDIT.md)。没有设置参数或就绪放行功能；本批真实采集服务不可用，不能据此宣称实际参数比对通过。
