# 受控定位入口适配

本包不启动底盘、导航或 SLAM，不创建第二个任务管理器。它由已有运行管理器注入 `LocalizationContextAuthority`、新鲜停止/生产者交接采集器、地图目录解析器及 ROS node。导入模块不会初始化 ROS。

## 组成及顺序

`endpoints.py` 盘点本工作区 Humble SLAM Toolbox 实际使用的四个变更入口：`/initialpose`、`/slam_toolbox/deserialize_map`、`/slam_toolbox/clear_localization_buffer`、`/slam_toolbox/pause_new_measurements`。只读取图及序列化服务不改变定位身份，不在这张表里。

`LocalizationChangeCoordinator.execute()` 先失效旧上下文并撤销其授权，再等待可信停止采集器。采集器必须核对当前任务/租约、观测新鲜度、轮速停止窗口及旧生产者的停止，不能仅返回缓存布尔值。确认后只转发一次；服务超时进入 FAULT，重复 request_id 仅查询原记录，绝不重放原生变更。等待停止上限默认 10 秒，这是软件实验值，未替换任何实车超时。

`NativeLocalizationPort` 使用私有 topic/service，异步客户端的完成由外部 ROS executor 处理；协调器的有界等待在独立工作线程运行，不对同一个 node 再次 spin。`ControlledLocalizationIngress` 用容量为 1 的队列承接公开入口，四类操作共享同一协调器。状态回调异常不会杀死唯一工作线程。服务响应仅表示接收到原生响应，initialpose publish 更只表示排队发送。

转发后保持 VERIFYING。已有 Manager 通过当前 change_id、实际地图版本、发布端身份、新鲜 TF 和单独的对齐确认调用 `confirm()`，得到新的 context_id。原 E1 的任务/路径/返航点不能改标为 E2 后继续。`load_ack_verified` 始终保持 false，因为当前 SLAM 接口没有内存世代回执。

## 接入约束

`rosdemo_mapping/launch/localization.launch.py` 新增 `localization_private_prefix`。空值保留当前支持的旧入口；非空时四个原生入口必须全部 remap 到 `endpoints.native_remappings()`，并由同一个运行管理器安装 ingress。只设置这个参数并不会自动创建管理器、停止采集器或确认流程。

本次没有把该选项接入默认 runtime 模式切换，也没有启用真实速度出口。不能只启用 remap 就宣称整套 W2 已部署。原生私有名称属于合作式隔离；相同 DDS 域里有权限的进程仍可能直接访问它，不是 DDS 权限控制。重启、更换发布端、模式变更、时钟异常仍需要运行管理器显式失效处理。

## 隔离验证

`tools/validation/localization_gateway_ros_preview.py` 使用真实 ROS 消息/服务与假 SLAM 服务端，固定 localhost 测试域和 `/test/foundation/localization/...`，不运行 SLAM、不打开设备、不发 `/cmd_vel`。统一软件验证入口会构建安装后运行该验证。它证明请求顺序、线程和协议交互，不证明真实地图定位精度、停车距离或所有 ROS 旁路已封闭。
