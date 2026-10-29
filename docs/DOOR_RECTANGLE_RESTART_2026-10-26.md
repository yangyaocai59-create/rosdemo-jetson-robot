# 门口重新建图：前6m、左1m、右9m

用户确认车辆已放回门口、朝向正确、线缆固定、四轮无阻挡，明确授权只清除一次故障；
若再次发生故障即停止，不自动再清除或反复尝试运动。

## 上次停止

会话room_20261026_145930已从零成功启动并行驶，后因Base fault: HEALTH_MANAGER停车，
保存map_002，未完成建图/返航。转向指令0.40rad/s时一轮反馈接近0，用户报告现场有线缆。
现象与卡线相符，但没有进一步诊断可确认具体故障轮及唯一原因，不能当作已排除电气故障。
已保留原会话与故障证据，不为本次重新开始加载旧地图。

## 一次故障清除

独立域97、LOCALHOST_ONLY=1，仅启动现有底盘驱动，速度入口remap为
`/maintenance/no_motion_input`，没有速度发布者；不启动导航、EKF、SLAM或UART调试口。
通过原服务`/rosdemo_base_driver/clear_fault`调用一次，返回成功：
`fault cleared; USB session will be rebuilt and a fresh cmd_vel is required`。
之后STATUS为IDLE、runtime_fault=0，四轮速度0，连续观察期间无非零轮速。
维护驱动已正常SIGINT退出；未修改/烧录固件、校准或发出非零速度。
证据：`logs/maintenance/cable_fault_clear_20261026/{driver.log,result.json}`。

## 新范围与0.2.6

以门口停车点为(0,0)、初始车头为前方，范围为前6m、左1m、右9m，共6×10m。
ROS坐标x向前、y向左：rectangle=[0,6,-9,1]。
CLI新增可选`--left`，不指定仍为0，保持既有前方/右方命令兼容。
保留start_corner配置标识以兼容既有任务，本次起点位于矩形后边缘。
修正独立监督边界取max(left,0.45)，不再把新增的左1m截为0.45m。
两个代价地图使用同一物理范围，中心/路径另保留整车包络与安全留距。
仍保留起点后方最多45cm的局部进出/返航补丁，不扩大成整条后方通道。
范围约束探索行驶，不裁剪SLAM传感器图：雷达可看见边界以外，地图可能显示范围外物体。

本机编译成功，一轮55项检查通过（2.70秒），包含CLI范围转换、监督边界、
物理mask、车体中心留距、局部起点补丁及既有回归。
日志：`logs/development/bounds_6_forward_1_left_9_right_20261026/check.log`。
尚未执行此新范围的实车建图，不把离线检查和清故障写成建图验收通过。

## Jetson端用户启动命令

```bash
bash ~/rosdemo_jetson_ws/tools/room_mapping.sh run --forward 6 --left 1 --right 9 --real
```

新建空白地图、新起点，无resume，用户自行执行。输入连续健康3秒后自动行驶，
探索最多600秒、可提前结束并返航，返航另最多180秒；速度仍为0.15m/s、0.40rad/s。
PC仍使用room_mapping.rviz。再发生底盘故障即停，不自动清故障。
