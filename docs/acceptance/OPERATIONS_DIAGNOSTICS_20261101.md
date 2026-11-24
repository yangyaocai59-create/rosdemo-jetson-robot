# 操作整理与底盘诊断核对

日期：2026-11-01。用户要求先整理既有基础、再继续后续能力。本轮无运动目标、不修改或烧录固件、不清理用户数据、不提交 Git。

## 一次底盘 ERROR 的证据与解释

任务 `d324e094251f477c8b717bed47a3aa73` 第 281.50 秒有一条 `rosdemo_base/chassis` ERROR：`IDLE`、runtime/controller fault 均为 0、健康故障和急停未锁存，但请求角速度为 60 mrad/s；上一条为 IDLE/请求零，下一条为 ACTIVE/请求 -400 mrad/s，监督器本轮未记录 ready_error。单条诊断在任务记录中没有说明原始每帧 STATUS 是如何变化，不能确定持续时间或最终原因。

ROS 的 `decodeStatus()` 从同一条 52 字节 STATUS 载荷解析状态与请求速度，`ReadOnlySession` 保存对应解码对象；诊断在非 ACTIVE 且请求非零时设置 ERROR。因此“ROS 把两条 STATUS 消息拼在一起”没有证据。参考目录 `rosDemo-stm32-chassis-0.19.1` 中，固件将 runtime 状态与请求从同一个临界区复制的结构写进同一包；命令可以在 IDLE 接收并先更新请求，之后控制循环才切换 ACTIVE。**这是一种可解释该现象的源码推测**，不是已确定的实机根因：参考工程版本未从实板独立验证，也没有现场内部状态时序。

ROS 诊断仅把“只有非 ACTIVE 非零请求、不含 fault/ESTOP”的文本改为 `non-ACTIVE state with nonzero requested velocity`，保持 ERROR 等级及现有安全监督器判据；真正故障仍保留原通用错误文本。没有延时忽略、降级或绕过底盘保护。原始事件、上一轮 HEALTH_MANAGER 及其可能的轮反馈异常不改写。

Jetson 本机 `colcon build --packages-select rosdemo_base --symlink-install` 成功；`test_ros_messages` 12 项通过，其中覆盖该组合仍为 ERROR 和真实 fault 文本。`colcon test-result` 汇总中部分为历史结果，不作为本次全部测试结论。未启动底盘或实车验证新诊断。

## 操作与存储

- 新增 `docs/ROBOT_OPERATIONS.md`，区分 Jetson、PC、网页、建图、历史地图、寻物、取消、诊断、手动查看空间和语音边界；框架当前入口已链接。修正文档内固定 6 秒录音的过期说明。
- 网页原有按需只读统计新增 `rosdemo_jetson_ws/logs` 与 `.ros/log`，保留限时、文件数上限、跳过符号链接、不删除和不完整为下限的语义。临时目录测试 2 项通过，`git diff --check` 通过。
- 本机一次只读统计：地图约 3282.5 MiB，照片 223.0 MiB，任务数据 13.6 MiB，工作空间日志 1992.7 MiB，ROS 日志 124.4 MiB，均显示统计完成；磁盘可用约 98 GiB。没有删除文件；未来清理需先确认地图引用、任务状态和备份。

## 后续能力

现有 XVF3800 本地识别与任务事件接口可作为扬声器接入基础。扬声器尚未到位；本轮仅整理接口，不声称语音播报、回声消除或端到端交互完成。语音合成依赖、播放路由和硬件测试应在设备接入后按实际情况确定；大模型和自动执行未启用。

重新启动网页后加载新版存储显示；下次正常启动底盘驱动时加载本次本机编译的 ROS 诊断文本。实机诊断显示及真实故障仍未本轮验证。
