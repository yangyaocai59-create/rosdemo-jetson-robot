# rosDemo Jetson Robot

> 当前项目进度与验证边界见 [`docs/progress/PROJECT_STATUS_20261124.md`](docs/progress/PROJECT_STATUS_20261124.md)。开发快照发布在 `delivery/current-project-2026-11-24` 分支；它基于 `snapshot-2026-10-29`，不是正式冻结发布。语音当前为固定6秒，历史自动句末结束说明不适用。

Jetson 上的 ROS 2 移动机器人项目：底盘通信、轮速/IMU融合、激光建图定位、导航与自动探索、D455目标识别拍照、XVF3800语音和任务网页。

## 当前基线

- Jetson Orin Nano Super 8 GB，Ubuntu 22.04 / ROS 2 Humble / JetPack 6.2 系列；安装版本见 `dependencies/platform-baseline.json`。
- 相机用于识别、测距和拍照；当前生产导航采用雷达避障。深度障碍实验包保留，但不作为已启用能力。
- 自动建图及返航、地图重载、瓶子搜索已有现场运行记录；2026-10-29新增恢复入口与拍照超时返航仅完成离线验证，尚待实车验收。
- 语音为 SenseVoice CPU 识别，固定录音6秒，确认后提交任务；声音播放尚未部署。
- STM32 固件独立维护，本仓库不烧录、不自动清除底盘故障。

## 源码组织

`src/rosdemo_*` 是本项目包；`tools/` 包含运行入口、PC工具和任务/视觉/语音组件；`docs/` 保存说明和验收记录。
`src/sllidar_ros2` 保留已使用源码快照与原许可证；另外两个上游仓库使用锁定提交和补丁恢复，详见 `dependencies/README.md`。

## 获取与编译

建议仍使用 `~/rosdemo_jetson_ws` 目录。部分现有配置包含本机路径、串口及IP，换机器必须按迁移说明核对。

```bash
# clone本项目后，在仓库根目录执行
python3 tools/repository/upstream.py restore
source /opt/ros/humble/setup.bash
rosdep install --from-paths src --ignore-src -r -y --rosdistro humble
colcon build --symlink-install
source install/setup.bash
```

系统ROS安装、Jetson驱动与模型环境单独准备。不能复制另一台机器的build/install/虚拟环境。
模型权重、地图、照片、运行日志和口令不在Git中；这份源码仓库不等于一台可立即行驶的克隆机器。

## 操作入口

- 自动建图：`tools/room_mapping.sh`，详细说明见 `src/rosdemo_auto_mapping/README.md`。
- 视觉及搜索：`tools/camera/SEARCH_QUICKSTART.md`。
- 当前统一入口：`docs/architecture/FRAMEWORK_CURRENT.md`，Jetson执行 `bash tools/runtime.sh serve`；历史脚本入口仍保留兼容。
- 语音：`tools/voice/README.md`，当前固定6秒录音；历史文档中的自动句末结束描述不代表当前配置。
- 当前开发进度：`docs/progress/FRAMEWORK_OPTIMIZATION_PROGRESS.md`；验证计划：`docs/progress/NEXT_VALIDATION_CHECKLIST.md`。
- 当前项目快照、已验证范围与未完成项：`docs/progress/PROJECT_STATUS_20261124.md`。

打开网页不会启动运动。地图和激光定位需核对后才运行真实任务；运动取消、故障门控和现场急停始终保留。

## Git与发布

本仓库采用单仓库管理自研模块。主分支保存可追溯基线；功能开发用短分支；发布用标签。
提交前执行 `python3 tools/repository/upstream.py verify`，避免遗漏上游本地修改。修改上游后须同步补丁和lock清单，不能只提交自研包。
当前标签为源码快照，不表示所有功能已完成实车验收。

详见 `docs/REPOSITORY_POLICY.md`。旧工作空间README归档在 `docs/WORKSPACE_README_20261018.md`，仅作历史参考。
