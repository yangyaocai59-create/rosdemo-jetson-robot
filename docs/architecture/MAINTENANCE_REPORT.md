# 只读配置与存储核对

在 Jetson 本机或 SSH 终端执行：

```bash
python3 ~/rosdemo_jetson_ws/tools/maintenance_report.py
```

无需启动ROS、相机、导航或网页。报告只读取固定配置清单、文件元数据，不读取日志正文、口令、图像或录音。不会删除、压缩、旋转日志，也不发送运动。

保存报告时使用尚不存在的路径，防止覆盖旧证据：

```bash
python3 ~/rosdemo_jetson_ws/tools/maintenance_report.py --output ~/maintenance_report.json
```

可选 `--receipt /实际路径/stack_....launch.json` 核对某次启动记录中的文件指纹是否已变化。不要把 `.log` 当成回执。旧启动没有回执的情况保持未知，不推定启动参数一致。

## 如何解释结果

- `installed_resources` 比较固定清单中的src与install内容，支持独立安装和合并安装；symlink-install同文件单独标识。`different` 表示磁盘文件不同，须核对构建与环境来源，不能直接在线重载。
- `launch_inputs` 检查回执保存后磁盘输入是否变化。回执缺失、记录不完整、文件不可读均明确保留，不作为就绪依据。
- 上述两项**不等于实际ROS参数**。它们不能证明运行中的节点已加载新文件，或使用本工作空间；`effective_runtime_parameters_verified`始终为false。实际运行参数采集仍需独立实现。
- `storage` 是普通文件逻辑大小，不是实际磁盘块占用。每个目录最多扫描20000个条目，不跟随符号链接，不读取文件内容；截断或读取错误时只能视为不完整统计。文件在运行中可能变化，报告不是原子快照。
- `older_than_30_days_bytes`只是年龄统计，**不是可删除空间**。

## 保留规则

当前全部保留，不设置自动删除。地图、位姿图、照片、任务回执及验收证据不按年龄清理；活动日志不截断。以后确需回收空间，先识别不再打开的运行/编译日志，给出明确文件清单并备份，再另行执行。维护报告本身不提供删除入口。
