# 通用任务基础层

入口为任务网页API和runtime.sh。已有默认关闭运动的ROS Action候选包，未启用外部大模型服务。
skills目录接口描述实际可执行技能；自然语言/未来模型只能提出白名单技能，提交仍走同一任务管理器和现场确认。
所有模块不拥有底盘速度发布权。

2026-11-10新增隔离核心见 `docs/acceptance/FOUNDATION_NEXT_SIX_SOFTWARE_20261110.md`。`motion_authority`、`localization_epoch`、`foundation_session`等模块不初始化ROS或设备；新增ROS Guard只允许测试输出，不能将其存在等同于真实生产控制链已迁移。统一软件验证入口为 `tools/validation/next_six.py`，实际依赖和冻结结果由报告明确记录。

- policy.py：读取config/robot_policy.json，有限范围校验；安全边界不能通过任务请求任意覆盖。
- contracts.py：技能提案和结构化错误，未知动作拒绝。
- evidence.py：保存配置与源码指纹，标明未提交工作树，记录不含口令。
- observation.py：本轮视角账本，仅避免同一位置/朝向重复观察，不把遮挡区域算成已搜索。
- world.py：所选地图、定位初值、实时观测、本轮出发点、历史信息分别标识；超过5秒的检查不冒充实时位姿。
- system_status.py：内存、磁盘、温度；低磁盘拒绝新任务，内存/温度提示。未标定电池SOC不做里程或自动返航判断。
- announcements.py：播报去重、过期和优先级逻辑；录音时不取出播报。`tasks/speech_output.py` 可选地连接本地TTS，默认关闭；尚未验收实物扬声器和回声。

通用find_object当前支持bottle/apple/cup/book。原find_bottle保持兼容。新增类别尚需实物验收。
恢复任务沿用原目标和原出发点，新任务不读取历史瓶子位置。

未来语言模型适配器输出仅允许 {action,target} 提案。服务端验证后返回待确认计划；不接受shell、速度指令、地图坐标或自动确认标志。复杂组合任务仍需显式实现可验证的技能流程。
