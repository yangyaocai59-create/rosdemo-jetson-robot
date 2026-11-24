# 视觉诊断与压缩预览静止联测 · 2026-10-31

## 范围与结果

已完成检测器内部轻量诊断、共享JPEG预览缓存、带框图像压缩传输，并在定位/Nav2同时运行时完成静止检查。
相机保持640×480×15，TensorRT YOLO11n FP16与0.35阈值保持原值；不修改固件、运动安全门控或相机点云配置，不提交Git。
本次不构成动态盲搜、运动中漏检率或模型准确率验收。

## 变更

- `vision_metrics.py`：每路最多512个数值样本，近10秒窗口；接收时间和图像源时间分别记录。
- `detect_objects.py`：`/perception/health` 1 Hz小消息；保留旧检测JSON接口与严格同帧深度换算。原始RGB与压缩带框图像均按订阅需求生成，上限3 Hz。
- `preview_cache.py` / `preview.py`：两个网页客户共用一份合成JPEG，编码上限5 Hz；旧源图像过期显示STALE，状态页报告源时间年龄；无客户取消图像订阅。
- `start_detection.sh`：8082选择标准`CompressedImage`带框话题；原RGB带框接口仍兼容。相机原始图像、识别与照片链路均不改成有损压缩。
- `check_vision.py`：只采集小诊断消息，不再增加大图像订阅。输出文件排他创建；无消息返回非零退出码。

## 命令与测试

```bash
python3 -m unittest discover -s tools/camera/tests
python3 -m py_compile tools/camera/detect_objects.py tools/camera/preview.py
bash -n tools/camera/start_detection.sh
```

最终75项测试通过，含并发同帧深度、旧源帧拒绝、统计过期、缓存容量、双客户复用、图像过期、压缩图像源header保持、无订阅不制作预览。没有重复无变化的测试批次。

真实静止加载同一保存地图与导航配置，使用 `ros2 launch rosdemo_exploration bringup.launch.py enable_motion:=false external_navigation:=true ... slam_mode:=localization`，未启用探索或发送目标。
active bundle: `/home/jetson/rosdemo_tasks/search_environments/1793431376941023907`。
相机启动：`bash tools/camera/start_object_vision.sh all`。
采集：`python3 tools/camera/check_vision.py --duration 45 --output <新证据文件>`；另用只读TF/轮反馈探针采集30秒。

## 静止联测观测值

前段为新诊断/共享缓存＋旧RGB预览，后段为压缩带框预览；每段打开两个本机HTTP客户约12秒，其余时间关闭预览。两段不是多轮严格性能基准，不能将所有差异归因于压缩。

| 指标 | RGB带框传输 | JPEG带框传输 |
|---|---:|---:|
| 45秒内采到health | 43条 | 43条 |
| 两端health累计结果差/源时间差 | 7.09 Hz | 7.83 Hz |
| 近10秒接收频率的中位数：RGB | 9.42 Hz | 10.02 Hz |
| 近10秒接收频率的中位数：深度 | 11.95 Hz | 12.05 Hz |
| 末10秒结果年龄p50/p95 | 102/128 ms | 103/149 ms |
| 末10秒推理及深度处理p50 | 37.7 ms | 36.5 ms |
| 末10秒同帧深度匹配 | 64/72 | 81/84 |
| 网页两次快照颜色源年龄 | 0.836/1.832 s | 0.454/0.546 s |

网页值只是两次状态快照，不是整段最大值或PC端到端显示延迟。
压缩版两个客户分别收到53个JPEG边界，共享缓存编码52次；客户退出后clients=0，frames清空。保留的最后JPEG缓存只有一张，不会累计历史。
内存静止采样available约2793MiB，swap使用0；不是长时间内存泄漏测试。

最终30秒底盘反馈最大轮速为0，监督器enabled=false，ready_error_code均NONE；/scan最大接收间隔0.140秒，map→odom最大间隔0.060秒，/odom最大间隔0.040秒。map→odom源年龄约-0.2秒是现有定位TF前置时间戳，未在本轮修改或据此推断时钟错误。
测试结束已停止临时定位/导航栈，视觉与原有网页服务保留。

## 仍未解决与下一优先项

完整栈下，检测器实际RGB/深度接收少于配置15 FPS；本次将问题分层暴露出来，没有证明根因一定是DDS或相机硬件。
下一步若优化，应对同机大图像传输做有边界的静止对照，先区分驱动发布与识别接收；不要直接提高到30 FPS、降低检测阈值或放宽停车保护。
模型精度与搜索成功率仍需单独判断；此次没有重新训练模型、引入VLM或改变搜索策略。

证据目录：`logs/acceptance/vision_diagnostics_20261031/`，包括原始health、preview状态、轮速/TF、进程日志、测试日志、对照摘要和源文件SHA256。
用法见 `tools/camera/VISION_RUNTIME.md`。

## 参考

[Ultralytics Predict](https://docs.ultralytics.com/modes/predict/) 的实时最新帧策略；[RealSense ROS](https://github.com/realsenseai/realsense-ros#efficient-intra-process-communication) 对同进程零复制条件的说明。仅参考适用设计，没有拉取替换当前稳定依赖或声称Python跨进程已经实现零复制。
