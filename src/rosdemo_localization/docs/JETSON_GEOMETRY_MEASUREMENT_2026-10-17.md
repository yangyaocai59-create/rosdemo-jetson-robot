# Jetson 实体尺寸复测记录

日期：2026-10-17，Asia/Shanghai。

来源：用户现场测量并报告“前后轮中心轴18.5 cm，左右轮中心距离21.5cm”。记录为用户测量结果，未由软件独立测量；工具、测量不确定度及前后左右分项读数未提供。

| 项目 | 本次更新前源码值 | 用户本次测量 | 差值 |
|---|---:|---:|---:|
| 前后轮轴中心距（wheelbase） | 180 mm | 185 mm | +5 mm |
| 左右轮中心距（physical_track_width） | 210 mm | 215 mm | +5 mm |
| 车轮外径 | 65 mm | 本次未提供 | 待核对 |
| ROS 里程计有效轮距（geometry.track_width_m） | 395 mm | 不能由实体中心距直接确定 | 保留现值，待转向标定 |

原值来自正在使用的模型 `src/rosdemo_description/urdf/rosdemo.urdf.xacro` 和底盘发布配置 `src/rosdemo_base/config/base_driver_release.yaml`。旧版简化模型 `src/rosdemo_base/urdf/rosdemo_base.urdf.xacro` 同样使用180/210 mm实体中心距。

## 原有效轮距的来源

以下是仓库已有历史记录的引用，不是本次Jetson重新执行的测试。`src/rosdemo_base/docs/R5_CALIBRATION.md` 记录2026-09-25在瓷砖地面上的四次转向标定：

| 旧试验 | 当时人工估计实际转角 | 推算有效轮距 |
|---|---:|---:|
| CCW-1 | 约+285° | 0.406066 m |
| CW-1 | 约-280° | 0.400714 m |
| CCW-2 | 约+300° | 0.384750 m |
| CW-2 | 约-290° | 0.387103 m |

历史均值0.394658 m，最终采用0.395 m；旧角度也有人工估计限制。该值是轮行程到车体转角的经验系数，不能把它当成左右轮的尺量间距。

四轮滑移转向时，轮胎横向滑移及地面、载荷、速度会影响有效轮距。ROS计算 `yaw_delta=(right_travel-left_travel)/effective_track_width`。即使实体间距改为215 mm，也不能据此把0.395 m直接改成0.215 m；否则同样轮反馈下转角会放大到约1.84倍。

## 本次转角证据限制

用户已明确先前三轮约90°转向主要靠目测，缺少量化的实际角度与对齐误差。IMU/RAW v2解码路径、样本连续性和运动冻结已有验证，但“IMU接近目测90°”不构成独立精度证明，也不能用IMU自身输出反过来证明其比例精确。

在可靠实测转角缺失前，不从上述目测记录拟合或发布新有效轮距。后续标定还需要左右两侧轮行程（ROS已可记录）、实际车体转角和测试地面/载荷条件；前后轴距本身不直接进入当前差速里程计转角公式。

## 应用状态

用户随后要求继续安排最新尺寸与后续计划。2026-10-17已将正在使用的`rosdemo_description/urdf/rosdemo.urdf.xacro`和旧版简化`rosdemo_base/urdf/rosdemo_base.urdf.xacro`的实体轴距更新为0.185m、左右轮中心距更新为0.215m。旧参数备份、新模型输出和验证结果保存在`/home/jetson/rosdemo_jetson_ws/logs/acceptance/geometry_update_20261017_201312`。

Jetson本机执行：

```bash
source /opt/ros/humble/setup.bash
cd ~/rosdemo_jetson_ws
colcon build --packages-select rosdemo_description rosdemo_base --symlink-install --executor sequential
```

结果：两个包成功。对安装后的完整模型、旧版简化模型和仿真drive模型生成URDF并解析，四轮中心x为±0.0925m、y为±0.1075m、z为0；相对更新前模型，仅四轮中心间距及仿真轮间距变化。IMU/雷达等其他节点和变换与旧模型一致。底盘两个参数配置文件及EKF配置SHA256保持不变，有效轮距仍0.395m，轮径仍0.065m。未启动任何硬件节点、运动、SLAM或Nav2，未改固件或安全门控。

后续先建立可靠实际转角参照，再在同一地面和负载下做左右转标定及验证。可用完整一圈回到同一方向标记减少90°估角困难，但实施前必须确认线缆允许，不自动执行。实体几何更新不等于里程计有效轮距已重新标定。
