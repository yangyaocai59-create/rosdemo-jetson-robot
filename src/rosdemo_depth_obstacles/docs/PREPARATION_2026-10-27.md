# D455 融合接口准备记录

## 本轮范围

仅准备软件；相机尚未用支架固定。没有启动相机、雷达、底盘、导航或
自动探索，没有发布安装 TF，没有接管任何速度话题。

新增独立包 `rosdemo_depth_obstacles`：

- PointCloud2 输入 → 原始采样时刻 TF → 地面高度筛选、自车区域剔除、体素降采样。
- 输出 `/perception/depth/obstacles`；状态 `/perception/depth/diagnostics`。
- 两个开关 `enabled`、`mounting_confirmed` 默认均关闭。
- 独立 D455 点云参数候选、局部代价地图片段、安装测量记录。
- 代价地图片段默认关闭；清除功能待实物验证，不作为可驾驶配置。

相机位置仍是机身中心相对 base_link 的 `(150, 0, 85) mm`，水平朝前。
这不是驱动 camera_link 的原点，不能直接发布成镜头 TF。

## 验证

- Jetson 本机 `colcon build --packages-select rosdemo_depth_obstacles --symlink-install` 通过。
- 单轮离线测试8项：首轮5项通过，3项因测试夹具采用 SYSTEM_TIME、消息采用
  ROS_TIME 失败；修正测试夹具后仅复测受影响3项，均通过。未重复健康测试。
- 测试覆盖：无效点、范围/高度过滤、光学坐标轴变换、自车过滤、降采样、
  无效旋转、过期/未来时间戳、错误frame、缺失TF、全无效深度不发布、保留采样时间。
- 默认节点实际实例化检查：无订阅；只有 diagnostics、rosout、parameter_events
  发布者；无点云输出、无TF发布、无速度输出。检查完成后节点已退出。
- YAML解析通过；已安装launch参数检查通过。
- 基线SHA256确认原相机、导航、探索、URDF配置本轮未变化。

原始日志：`~/rosdemo_jetson_ws/logs/acceptance/depth_obstacles_preparation_20261027/`。

## 尚未验收

没有进行真实点云吞吐、安装外参、地面/雷达对齐、动态障碍清除或实车避障验收。
当前过滤阈值只是假设平地的候选值；没有坡面拟合或落差检测能力。
相机断流诊断尚未接入车辆停止门控。不能把代价地图源的更新率配置等同于
已验证的急停机制。先固定支架并复测整车外廓，再按 README 的后续步骤推进。

现有雷达建图命令不需要修改；无需为了这些准备项再开车测试。
