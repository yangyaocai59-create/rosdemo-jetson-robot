# 运动入口盘点：源码核对，未代表运行时互斥已验收

这份记录依据源码和启动配置整理，并非对当前 ROS 网络和实体车的实时测量。目标是给 P2 的运动权交接设计提供边界；本轮没有改变速度路由、安全门控或固件。

```mermaid
flowchart LR
    Web[网页或语音任务] --> TM[TaskManager 与本机持久占用]
    CLI[常用建图和寻物 CLI] --> TM
    TM --> Search[寻物执行器]
    TM --> Map[自动建图执行器]
    Search --> Goal[Nav2 NavigateToPose]
    Map --> Goal
    Goal --> Controller[Nav2 controller_server]
    Controller --> Raw[/navigation/cmd_vel_raw]
    Raw --> Smooth[velocity_smoother]
    Smooth --> Collision[collision_monitor]
    Collision --> Guard[scan_cmd_vel_guard]
    Guard --> Cmd[/cmd_vel]
    Teleop[PC 或本机键盘] --> Cmd
    Other[其他 ROS 发布者] --> Cmd
    Cmd --> Base[rosdemo_base_driver 与 STM32 安全逻辑]
    Supervisor[exploration_session] -.检查状态和发布者并请求取消导航.-> Goal
```

- 真实导航配置由 `src/rosdemo_navigation/launch/navigation.launch.py` 将 Nav2 输出串接速度平滑、碰撞检查和雷达超时守卫；预览配置输出到 `/navigation/cmd_vel_preview`。真实配置的最后输出是 `/cmd_vel`。
- `src/rosdemo_exploration/scripts/exploration_session.py` 会检查 `/cmd_vel` 发布者列表、输入和心跳；发现不符会拒绝或暂停导航。这依赖 ROS 发现与定期检查，**并非所有发布者经过同一个不可绕行的速度仲裁器，也不能保证发现冲突之前其他发布者没有发送过速度**。
- `src/rosdemo_base/src/base_driver_node.cpp` 直接订阅 `cmd_vel`；PC 遥控和其他 ROS 节点如果直接发布到相同话题，并不经过 `scan_cmd_vel_guard`。底盘自身门控和固件安全逻辑仍存在，但本地任务文件锁无法替代它们。
- 寻物和建图分别创建 `/navigate_to_pose` 客户端。任何能够访问同一 ROS 网络并发送该 Action 的节点，理论上都可能绕开网页任务管理；固定 Action 名或节点名不是身份认证。
- 新管理器对网页、语音及已迁移的常用 CLI 使用协作式本机持久占用。`Runtime.processes()` 只扫描 Jetson 本地进程，并不能证明另一台 PC 的遥控退出；维护回退、旧的独立 `launch/start/return-home` 及直接 ROS 客户端仍需明确隔离。

后续若要声称全入口仲裁，需先设计可观测的统一运动输入和执行权交接，纳入任务、人工遥控与导航目标，并处理节点重启、丢失心跳、DDS 发现延迟及未授权直接发布；不能简单依赖节点名、停止某个进程或放宽看门狗。新路由必须先在隔离域/替身下验证，实际控制权交接单独进行受控实机验收。现阶段保持现有路径和门控。
