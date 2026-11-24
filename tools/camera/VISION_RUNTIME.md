# 视觉接收、识别和网页预览（2026-10-31）

相机配置仍为 RGB/对齐深度 640×480、15 FPS；YOLO11n TensorRT FP16 输入 640×640，检测阈值 0.35。
识别循环上限约 10 Hz；网页识别框画面上限 3 Hz，合成预览上限 5 Hz。这三个频率不同。
网页不刷新不能直接判定检测停了，也不能用一个新开的原始图像订阅器测到的频率代替识别器实际收到的频率。

## 正常使用

Jetson 终端，仅启动视觉，不会启动底盘或提交运动：

```bash
bash ~/rosdemo_jetson_ws/tools/object_search.sh vision
```

如果任务管理器已经启动 vision，不要再运行一份。PC 浏览器仍使用 `http://192.168.43.3:8082`。
无需更新 PC 脚本。8081 原始颜色/深度预览保留；8082 改用 `/perception/annotated/compressed` JPEG 传输。
原 `/perception/annotated` RGB 话题保留兼容，仅在有人订阅时生成；搜索、测距及拍照不使用压缩预览。
两个浏览器客户共享一次合成 JPEG 编码；最多两个客户。关闭全部预览后会注销图像订阅，不继续制作识别框画面。
源时间超过两秒的图像显示 STALE，不把新收到的旧帧当成实时画面；HTTP 状态同时报告接收年龄与源时间年龄。
RGB 与右侧深度面板为各自最新画面，网页并非同步测量工具；检测中的深度仍要求严格同时间戳。

## 小数据诊断

Jetson 另一个终端运行（视觉须已启动）：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$HOME/rosdemo_jetson_ws/src/rosdemo_navigation/config/fastdds_udp.xml"
python3 ~/rosdemo_jetson_ws/tools/camera/check_vision.py --duration 30 \
  --output "$HOME/vision_health_$(date +%Y%m%d_%H%M%S).json"
```

只订阅每秒一次的 `/perception/health`，不复制原始图像、不调用服务、不发送速度。
输出文件不允许覆盖。无诊断消息时退出码为 1；收到消息仅说明采集成功，不等于视觉或运动验收通过。
诊断来自识别节点自身回调：

- `color/depth`：近10秒实际接收频率、最大间隔、最后接收年龄、源时间年龄。
- `result`：有效检测结果频率、推理及深度处理耗时、结果源时间年龄、同帧深度匹配数。
- `counters`：累计接收/结果及源时间拒绝数。匹配数按帧计，不等同于瓶子深度有效数。

窗口有限（每路最多512条），没有历史图像缓存。停流后接收年龄增长、窗口频率归零。
消费者也必须检查 health 消息本身的更新时间，不能永久沿用旧诊断。
诊断不参与现有运动许可、目标确认或照片坐标验收，不替换这些规则。

## 参考与边界

- [Ultralytics 官方 Predict 文档](https://docs.ultralytics.com/modes/predict/) 的 `stream_buffer=false`：实时场景避免排队旧帧。当前独立 TensorRT 实现采用有界最新帧接收，不引入另一套推理框架。
- [RealSense ROS 官方项目](https://github.com/realsenseai/realsense-ros#efficient-intra-process-communication)：零复制依赖同进程组件；现有 Python 识别器不是这种结构，不能仅打开参数就宣称零复制。本次没有更换驱动或 DDS 传输。

优化预览延迟不等于提高模型识别精度。全栈下颜色/深度实际接收仍可能少于配置15 FPS；以实测诊断为准，不能据此宣布运动过程中所有漏检已解决。

## 导航就绪后启动视觉（2026-11-01）

统一管理器的 `search` 模式先启动定位导航，等待 `/navigation/startup_ready`、连续新鲜的暂停监督器状态和四轮静止，再启动视觉；随后等待新鲜的识别结果，画面中不必已有瓶子。导航和视觉等待预算分别为45秒、20秒，每次探针另有10秒进程超时。检查失败会显示原因并保留日志，不自动清除故障、重新校准、重启组件或提交任务。模式准备成功仍需核对RViz及任务就绪条件。

本机共享内存传输目前为显式可选项，原UDP为默认。先停止已有视觉，再在启动服务的Jetson终端设置：

```bash
export ROSDEMO_VISION_TRANSPORT=shm
bash ~/rosdemo_jetson_ws/tools/runtime.sh serve
```

然后在网页选择寻物模式准备服务；不要另开一份相机或底盘。如果网页服务已经运行，必须先正常停止它及其管理的组件，再改变环境变量；客户端终端设置变量不会改变已运行的服务。恢复默认使用 `unset ROSDEMO_VISION_TRANSPORT`，同样需要正常重启服务。

该选择仅影响相机和检测器，保留UDP以便与其他节点通信，导航继续使用原配置。配置为16MiB共享内存段，不表示零复制，也不改变检测模型、阈值、15FPS采样或运动门控。启动回执记录所选传输和对应配置哈希。PC传输及行驶中寻物效果未由本次静止检查证明。

## 视觉健康细分及导航复核

识别器的 `/perception/health` 同时给出最近10秒的接收速率、结果数以及 `diagnosis` 和中文 `diagnosis_messages`。它区分：彩色/深度输入缺失、输入仍在但结果中断、识别和深度处理耗时P95超过150毫秒、没有检测框、以及有框但没有有效深度。150毫秒只是诊断提示，不是识别或运动阈值；没有检测框也可能只是画面中没有目标。输入缺失发生在检测器接收端，不能单独证明相机硬件故障。健康消息本身超过2秒未收到时，`check_vision.py` 单独标记为过期，不能沿用旧数据。

寻物模式在视觉就绪后，会再观察雷达、轮式里程计、map到base TF、监督器与四轮状态，并只读检查导航生命周期管理器。数据在3.5秒的观测窗口持续符合限制才完成模式准备；失败时有限等待，超时显示原因，不启动任务或清故障。当前TF年龄上限0.7秒是此启动复核使用的保守值，未修改实际运行门控。就绪仍需任务前重新检查和人工核对定位。
