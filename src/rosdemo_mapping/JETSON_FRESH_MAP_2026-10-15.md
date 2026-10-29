# 新一轮建图启动记录

日期：2026-10-15，Asia/Shanghai。

用户在 PC 打开 RViz 后看到之前的地图。检查发现 `/map` 唯一发布者仍是
上一轮未退出的 slam_toolbox（launch PID 3643、SLAM PID 3722）；
没有运行 map_server，mapper.yaml 没有配置旧位姿图加载。
原因是 Jetson 上上一轮 SLAM 持续运行，不是 RViz 自动读取旧地图文件。

当前累计图已另存到
`/home/jetson/rosdemo_maps/before_new_map_2026-10-15_152054.*`，
栅格 `.yaml/.pgm` 与位姿图 `.posegraph/.data` 四文件均非空、保存成功。
原首图 `first_map_2026-10-15_142829.*` 的四项 SHA256 前后一致，未覆盖。

确认底盘 IDLE、fault=NONE、controller_fault=NONE、请求速度为零、无 `/cmd_vel`
发布者后，向已核对命令行的旧 mapping launch 发送 SIGINT；确认旧 launch 和
SLAM 都退出，再以同一 mapping.launch.py 启动新图，未加载旧位姿图。
新 launch PID 9995；底盘／定位 launch 3641、雷达 launch 3642 保持不变。
没有重校准、烧录、自动非零速度、Nav2 或探索器启动。

重启前地图 464×445、已知栅格 92391；新首帧地图 275×302、已知栅格 2891，
分辨率均 0.05 m，`/map` 唯一发布者仍为 slam_toolbox。
这证明重新开始累积地图，不代表新地图覆盖范围或闭环精度已经验收。
重启后底盘继续 IDLE、无故障。

命令、保存结果、哈希与新节点日志：
`logs/mapping/fresh_start_2026-10-15_152054/`；
当前进程索引为 `logs/mapping/current_processes.json`。

PC 不需要重新下载配置：现有 RViz 应自动收到新图；若有显示残留，
关闭该 RViz，再执行 `bash ~/rosdemo_rviz/start_rviz.sh`。
关闭或重开 RViz 不会开始新一轮建图；需要新图时，在 Jetson 保存并重启 SLAM。
接下来先完成这一轮小范围人工建图和地图质量确认，再继续 Nav2 预览。
