# 配置核对与存储预览

本批新增只读维护命令，比较src/install资源、启动回执指纹，统计固定数据目录。没有启动机器人、移动小车、重启服务、删除数据或提交Git。

验证命令：`python3 -m unittest discover -s tools/framework/tests -v`。
59项通过，包含新增4项测试：配置改变/丢失/非法路径、安装副本与符号链接、存储统计不跟随链接/不读取正文、扫描上限与缺失目录。

真实只读运行：`python3 tools/maintenance_report.py --output logs/acceptance/maintenance_audit_20261030/live_readonly_report.json`。

结果：固定清单9份ROS资源的src/install内容相同。扫描均未截断且无读取错误：ROS日志约105.1MiB、编译日志18.8MiB、验收证据1971.6MiB、地图会话3146.6MiB、任务配置3.9MiB。数据全部保留。容量是检查当时的逻辑文件大小，并非精确磁盘可回收空间。

本轮没有真实启动回执对照或ROS参数dump；回执差异功能通过临时文件验证，运行参数一致性仍未验收。现有网页不需要重启，新工具可以独立执行。

使用说明：`docs/architecture/MAINTENANCE_REPORT.md`。证据：`logs/acceptance/maintenance_audit_20261030/`。
