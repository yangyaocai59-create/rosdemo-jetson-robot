# D455 独立目标检测

官方Ultralytics YOLO11n COCO ONNX，下载来源与SHA256在models/yolo11n/source.json。TensorRT10.7在本机生成FP16引擎。模型沿用上游Ultralytics许可，第三方发布或商业分发前需核对上游条款。未安装PyTorch，未更换CUDA/TensorRT。

相机与检测均在ROS域95、本机通信；无cmd_vel发布或导航调用。当前只输出图像内目标框和相机光轴Z距离，不是地图位置。类别检测会有误报/漏报，YOLO框内深度可能含背景；小范围内侧ROI用有效值中位数和离散度过滤，输出null时不得当成零距离。目标跟踪、安装TF、导航联动均未实现。

Jetson终端1启动相机：
```bash
bash ~/rosdemo_jetson_ws/tools/camera/start_d455_preview.sh
```
Jetson终端2启动检测（相机已经运行时只执行此项）：
```bash
bash ~/rosdemo_jetson_ws/tools/camera/start_detection.sh
```
PC本地终端：
```bash
xdg-open http://192.168.43.3:8082
```
8081为原始图像预览；8082为检测框和距离预览。两者只读，上限5FPS，仅可信局域网使用。各自启动终端Ctrl+C停止；先停检测再停相机。

ROS输出：/perception/objects（std_msgs/String JSON，含源时间戳、optical_frame、类别、置信度、像素框、depth_z_m及有效率）；/perception/annotated（sensor_msgs/Image，沿用源时间戳）。没有匹配的新RGB-D帧超过1秒时发布stale空结果；消费者必须检查status和时间戳。每次推理只取最新的完全相同时间戳RGB/对齐深度，不累积处理旧帧。

模型构建原命令的默认动态shape被trtexec解释成1×3×1×1而失败，随后明确1×3×640×640构建。两份日志均保留在logs/acceptance/d455_detection_20261026；运行代码设定相同输入shape。

首次实测：固定shape引擎生成成功，保存图像推理约100ms（首帧含热启动开销）；在0.35阈值检测到远处person。当前红白容器未检出bottle，在0.10阈值诊断亦无bottle候选，保留为漏检案例，未降低正式阈值。此前80.5cm是人工选区测距，不算YOLO识别验收。PC8082实时预览和独立JSON输出已启动，待现场确认目标类别/距离；苹果尚未实测。


拍照入口（相机和检测正在运行时，在Jetson终端执行）：
```bash
bash ~/rosdemo_jetson_ws/tools/camera/capture_object.sh --target bottle
```
苹果改为`--target apple`。默认等待20秒，必须找到该类别且深度有效的检测，并匹配完全相同时间戳的RGB/深度。保存到~/rosdemo_photos/独立目录，包含color.png、detected.png、aligned_depth_mm.png与metadata.json。文件先写临时目录再完成重命名，不覆盖历史照片。相机参数、源时间戳、置信度、距离、文件SHA256一起保存；车体及地图位置为null，未测安装TF前不虚构。
首次80cm可乐瓶尝试未满足类别条件，20秒超时且未保存目标成功记录；预览显示目标被分到其他COCO类别。等待更稳定目标或后续检测优化，不将该次误分类算成验收通过。

茶饮瓶单次拍照通过：类别bottle，置信度0.723，光轴Z距离0.793m，中心ROI有效率100%，P90-P10=0.010m；用户参考约0.8m，不作为标定误差。完全同时间戳RGB/深度配对，保存时帧龄0.462s。三张PNG文件哈希/尺寸核验通过，深度PNG为uint16毫米值。照片：~/rosdemo_photos/bottle_20261026T134411Z_1793022251497915039。只证明此次成功，未证明长期类别稳定、苹果识别或导航定位。
