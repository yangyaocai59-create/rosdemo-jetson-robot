# 外部依赖

`lock.json`固定slam_toolbox与m_explore_ros2的真实上游提交，patches包含当前所有已跟踪修改和新增源文件。`patched_tree`可核对完整源码树，不只核对补丁文件。
`upstream.repos`可供vcstool导入上游原版；导入后仍须应用对应补丁，推荐使用以下恢复器：

```
python3 tools/repository/upstream.py restore
python3 tools/repository/upstream.py verify
```

恢复器不覆盖已有目录；存在版本或补丁差异会拒绝。首次恢复需要GitHub网络访问。
更新第三方代码时，先保存修改，明确选择新上游提交，重新生成包含新增文件的二进制Git补丁，再更新commit、patch_sha256、patched_tree并一起评审。

sllidar_ros2没有可追溯的原始Git提交，保留当前完整源码（含LICENSE），并提供文件校验清单；不能擅称它等同上游最新版。
各上游许可证仍适用于它们的源文件及补丁涉及内容。此快照不为整个项目新授予统一开源许可，公开发布前须检查已有包许可、模型与第三方条款。

模型不提交权重，来源和校验记录为voice_model.json、yolo11n_model.json。参考tools/voice/README.md、tools/camera下相关部署说明恢复运行环境。下载的权重、TensorRT engine、虚拟环境均不进入Git。Jetson架构相关engine应在目标环境验证/生成。
platform-baseline.json是当前安装版本记录，不是强制安装所有软件的脚本。
