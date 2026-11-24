# 实际运行参数只读采集

在Jetson终端执行（本机或SSH），输出路径须尚不存在：

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
python3 ~/rosdemo_jetson_ws/tools/runtime_parameters.py \
  --output ~/runtime_parameters.json \
  --reference ~/rosdemo_jetson_ws/tools/camera/nav2_object_search.yaml
```

工具只创建一个短时诊断节点，调用三个固定节点的GetParameters：底盘、EKF、controller_server。每节点最多等待服务1秒、响应2秒；不调用SetParameters，不启动机器人栈、不发布速度、不清故障、不提交导航。

清单含底盘几何/计数/TF/超时参数、EKF输入与融合选择、控制器频率/速度/转向及TF容差。只采集这些参数，不是完整参数dump。未设置的参数记为not_set，服务不可用记为unavailable；allowlist_complete仅指清单采集完整，绝不代表定位、安全门控或实车就绪。

`--reference`可省略。提供YAML时只比较该文件明确列出的节点参数，未列出记为not_in_reference；实际不同记为different。支持参数字典嵌套形式，不推断通配节点、launch覆盖或其他配置层；合法覆盖也可能产生差异，不自动纠正。节点不可用时没有可比较值，不能把空列表解释为全部一致。

每个节点保存采集起止时间，采集并非跨节点原子快照。运行节点修改参数后，旧报告不会更新；请保留报告作为当时证据。输出不覆盖旧文件。

源码/安装目录和启动回执核对是另一层，见MAINTENANCE_REPORT.md。两层报告共同用于排查，不能代替TF、定位及运动验收。
