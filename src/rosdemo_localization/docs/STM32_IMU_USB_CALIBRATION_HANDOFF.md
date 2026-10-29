# STM32 IMU USB 静态校准功能变更说明

> 后续说明：本功能已经交付并通过 ROS2 实车验收。由于现已确认整车会每天
> 完全断电，关于 bias 持久化的新需求以
> `STM32_IMU_BIAS_FLASH_PERSISTENCE_HANDOFF.md` 为准；该文档仅取代本文
> 第 5 节“不建议写入 Flash”的建议，本文其他协议与安全要求仍然有效。

本文档交给 STM32 固件开发者实施和烧录。Ubuntu/ROS2 侧不会直接修改或
烧录 `rosDemo` 固件仓库。

## 1. 目标

在不依赖 CH340 调试串口的情况下，允许上位机通过现有 USB CDC v1 协议
发起一次受控的 IMU 陀螺仪静态零偏校准，并能通过协议判断：

- 请求是否被固件接受；
- 校准是否仍在执行；
- 本次校准最终成功、因移动失败，还是被取消；
- 当前输出是否已经应用有效的运行时 gyro bias。

此变更不得启动电机，不得改变现有电机 PI、运动学、编码器、E-stop、
Fault Manager、IWDG、250 ms 命令超时、引脚或传感器坐标定义。

## 2. 当前实现（必须复用）

现有固件已经具备完整的静态校准算法：

- `Application/Diagnostics/imu_static_test.c/.h`
- `Application/Sensors/imu_service.c/.h`
- CH340 单字符 `i` 在
  `Application/Diagnostics/motor_open_loop_test.c` 中调用
  `ImuStaticTest_Start()`；
- `imuTask` 调用 `ImuStaticTest_ProcessSample()`；
- 采集 500 个新样本，约 5 秒；
- 检查重力模长、加速度峰峰值和陀螺仪峰峰值；
- 通过后调用 `ImuService_SetGyroBiasRaw()`；
- bias 当前仅在本次 MCU 运行期间有效，不写 Flash；
- USB `IMU_STATE` flag bit 1 已表示 `gyro_bias_valid`。

本任务应给这套算法增加 USB 入口和状态输出，不要复制第二套校准算法，
也不要更改现有阈值、量程、轴映射或单位。

## 3. 推荐方案

### 3.1 新增主机命令 `0x05 CMD_CALIBRATE_IMU`

保持协议版本为 `1`。这是向后兼容的新增消息类型，不改变任何现有消息的
编号、长度或字段偏移。

| 属性 | 定义 |
|---|---|
| message type | `0x05` |
| payload length | `0` |
| 作用 | 启动一次现有的 500 样本 IMU 静态校准 |
| 响应 | 复用现有 `0x80 ACK`，sequence 与请求一致 |

ACK result 语义：

- `OK`：请求已接受并开始采样，只代表“已开始”，不代表校准成功；
- `BAD_LENGTH`：payload 非 0；
- `STATE_REJECTED`：安全条件不满足、IMU 未就绪、已有校准在运行或其他
  诊断占用；
- `INTERNAL`：内部启动失败且不属于以上状态。

不要让主机直接上传或写入 bias 数值。bias 必须由 STM32 使用原始 IMU
样本和现有静态判定算法计算。

### 3.2 扩展 `IMU_STATE` flags，不改变 46 B payload

保留现有 bit 0..2，使用剩余 flag 位报告校准状态：

| Bit | 名称 | 含义 |
|---:|---|---|
| 0 | valid sample | 现有定义，不变 |
| 1 | gyro bias valid | 现有定义，不变 |
| 2 | service initialized | 现有定义，不变 |
| 3 | calibration active | 正在采集 500 个样本 |
| 4 | calibration result valid | 最近一次已接受的请求已经结束 |
| 5 | calibration last success | 最近一次结束结果为成功并已应用 bias |
| 6 | calibration last moved | 最近一次失败原因为静止性/重力检查未通过 |
| 7 | calibration last bias range | 静止但 bias 超出允许范围，未应用 |

状态转换要求：

1. MCU 冷启动：bit 3..7 全为 0，bit 1 为 0。
2. 接受 `CMD_CALIBRATE_IMU`：bit 3 置 1，bit 4..7 清零。
3. 成功结束：bit 3 清零，bit 4、5 置 1，bit 1 置 1。
4. 检测到移动：bit 3 清零，bit 4、6 置 1，bit 5 清零。
5. bias 范围失败：bit 3 清零，bit 4、7 置 1，bit 5 清零。
6. 取消：bit 3 清零，bit 4 置 1，bit 5..7 清零。取消不得改变原有
   bias；主机根据“result valid 且 success/moved/range 均为 0”识别取消。
7. 重新开始一次请求时，必须清除上一次的 result bits，避免主机把旧结果
   误认为新请求结果。

如果实现者认为 flags 无法清晰维护，也可新增独立的校准状态消息；但不得
扩展现有 `IMU_STATE` payload 长度，因为现有 ROS2 驱动严格按 46 B 解析。
优先采用上述 flags 方案。

### 3.3 为现有静态测试增加可查询结果

建议在 `imu_static_test.h/.c` 增加内部状态枚举和只读快照，例如：

```c
typedef enum
{
  IMU_STATIC_RESULT_NOT_RUN = 0,
  IMU_STATIC_RESULT_RUNNING,
  IMU_STATIC_RESULT_PASS,
  IMU_STATIC_RESULT_FAIL_MOVED,
  IMU_STATIC_RESULT_FAIL_BIAS_RANGE,
  IMU_STATIC_RESULT_CANCELLED
} ImuStaticResult;

ImuStaticResult ImuStaticTest_GetResult(void);
```

具体 API 名称可按固件风格调整，但 USB 任务只能读取一致的状态快照，不能
依赖解析 UART 日志。跨任务读写继续使用当前 FreeRTOS critical section
方式保护。

## 4. 固件安全互锁

固件自身必须执行以下约束，不能只依赖 ROS2：

### 4.1 接受校准请求的条件

只有同时满足以下条件才返回 ACK `OK`：

- `ChassisRuntime` 为 `IDLE`；
- 当前没有有效的非零速度请求，底盘控制器和电机均未激活；
- 四轮速度估计均为停止状态；
- E-stop 未锁存、Fault Manager 无关键故障；
- 调试电机测试、底盘测试和其他诊断均未占用运动路径；
- IMU service 为 `READY` 且当前样本 valid；
- 没有另一轮 IMU 静态校准正在执行。

现有 500 样本过程中的重力模长和峰峰值检查仍是最终静止性判定，不能因
上述启动前检查而删除。

### 4.2 校准执行期间

- 所有 `CMD_VELOCITY` 请求返回 `STATE_REJECTED`，不得进入 ACTIVE；
- 电机输出必须保持为零；
- `CMD_STOP` 始终具有优先权：停车并取消未完成的校准；
- 不得阻塞 USB、IMU、motor、safety 或 watchdog 任务；
- IWDG 的监督和刷新规则保持不变；
- 继续发布 STATUS、WHEEL_STATE、BATTERY_STATE 和 IMU_STATE；
- `IMU_STATE` 的 bit 3 必须在执行期间可见；
- 校准失败不得清除或覆盖此前有效的 bias；本次结果由新增 flags 单独表示。

### 4.3 连接丢失

USB 物理断开、CDC DTR 关闭或会话结束时，应取消未完成的 USB 发起校准，
且不得在重连后自动继续或自动重试。重连后的新校准必须由新的 `0x05`
请求触发。这与“重连后不得恢复旧速度命令”的原则一致。

CH340 的 `i` 和 `s` 行为应保留，便于固件开发和回归测试。UART 与 USB
不得同时启动两轮校准；第二个请求应被拒绝为 busy/state rejected。

## 5. 不建议在本次实现的内容

- 不建议将当前 MPU6050 bias 写入内部 Flash。bias 会随器件、温度和最终
  IMU 型号变化，而且当前 MPU6050 不是最终硬件。
- 不建议 MCU 上电后无条件自动校准。车辆可能正在被搬动或位于非静止
  环境，应由上位机在确认底盘静止后显式请求。
- 不新增姿态融合，不输出 orientation，不引入磁力计假设。
- 不改变 `sensor +X=forward, +Y=left, +Z=up` 和左转 `wz>0`。
- 不改变 USB VID/PID、已有消息编号、已有 payload 长度或 CRC 算法。
- 不改变电机控制、运动学或里程计参数。

## 6. ROS2 侧约定（供联调）

固件交付后，ROS2 驱动会单独实现：

1. 连接并同步后读取 `IMU_STATE`；
2. 仅在人工或明确的启动流程请求时发送 `0x05`；
3. 先确认底盘 IDLE、速度为零，并暂停接受 `/cmd_vel`；
4. 匹配 ACK sequence，ACK `OK` 后等待 bit 3；
5. 最长等待建议 8 秒；
6. bit 3 清零后要求 bit 4、5、1 均为 1，才宣布成功；
7. 失败、超时、断线或节点退出均发送/尝试 `CMD_STOP`，且不启用融合；
8. 断线重连后不自动重放校准请求，也不恢复旧速度命令；
9. 未校准时仍可发布原始 IMU 和明确的 diagnostics，但正式融合不得接管
   `/odom` 或 TF。

初期 ROS 接口建议使用显式服务（例如 Trigger 类型），不要在每次节点启动
时静默自动校准。无人值守自动流程需在人工联调通过后另行启用。

## 7. 固件验收测试

### 7.1 协议和兼容性

- 旧版主机未发送 `0x05` 时，所有 v1 行为和消息字节完全不变；
- `0x05` 正确帧得到同 sequence 的 ACK；
- 非零 payload 得到 `BAD_LENGTH`；
- 错 CRC、错误版本、拆包、粘包和噪声重同步行为不退化；
- `IMU_STATE` 仍为 46 B，100 Hz，所有原字段偏移不变；
- 更新 `Tools/usb_cdc_test.py`，加入只读状态解码和显式校准测试选项；
- 更新 `docs/usb_cdc_protocol_v1.md` 与交接文档。

### 7.2 成功路径

1. MCU 冷启动后确认 bias-valid bit 1 为 0。
2. 底盘静止、水平、电机为零，发送 `0x05`。
3. ACK 为 `OK`，bit 3 在采样阶段为 1。
4. 约 5 秒后 bit 3 为 0，bit 4、5、1 为 1。
5. 保持静止 30 秒，IMU 输出连续 80..120 Hz，无 timestamp 回退。
6. 静止 `angular_velocity.z` 均值应接近零；本机已有参考结果约
   `-0.00030 rad/s`，标准差约 `0.00057 rad/s`，但不得把该数值硬编码为
   固件阈值。
7. ROS 坐标方向保持：手动逆时针为正、顺时针为负。

### 7.3 拒绝和失败路径

- 底盘 ACTIVE、FAULT、ESTOP、诊断占用或 IMU 未 READY 时请求被拒绝；
- 校准期间发送速度命令，ACK 为 `STATE_REJECTED`，四轮不动；
- 校准期间移动/晃动车体，最终报告 moved failure，且不应用新 bias；
- 重复发送 `0x05`，第二个请求被拒绝，不重置正在进行的样本；
- 校准期间发送 STOP，立即取消且电机保持零；
- 校准期间拔 USB 或关闭 DTR，校准取消；重连后保持静止且不自动重启；
- MCU 复位后运行时 bias 再次无效，证明没有意外持久化；
- 校准失败时，Fault Manager、IWDG 和 USB telemetry 均继续正常工作。

### 7.4 回归安全测试

至少重新执行现有 USB safety、DTR stop、disconnect、soak、IMU monitor 和
wheel monitor 测试。任何校准相关逻辑都不得放宽 250 ms 速度超时或改变
断线停车行为。

## 8. 固件开发者交付物

请提供：

- 修改后的源码提交或补丁；
- 可烧录的 `.hex`（注明构建配置、日期和源码 commit）；
- 编译成功日志与新增/回归测试结果；
- 更新后的 USB CDC v1 协议文档；
- 更新后的 `Tools/usb_cdc_test.py`；
- 说明是否完全遵守本文 flags 定义；若有差异，必须提供逐字节协议表；
- 烧录后首次联调时保留 CH340，以便观察日志，但正式 ROS 运行不得依赖
  CH340。

## 9. 当前已验证基线

当前未改固件、通过 CH340 `i` 获得的基线如下，仅供回归比较：

- 500 样本，约 4999 ms，`PASS_BIAS_APPLIED`；
- gyro bias raw `[-111, -4, -83]`；
- IMU_STATE 约 100 Hz，READY/valid/bias 均有效；
- 手动逆时针约 90°：原始陀螺积分 `+93.53°`，影子 EKF `+93.65°`；
- 手动顺时针返回：原始陀螺积分 `-90.94°`，影子 EKF `-91.08°`；
- 地面前进、后退、顺逆时针影子融合测试均通过。

这些数值用于发现明显回归，不应作为另一块 IMU 或最终 MPU6500/其他 IMU
的固定校准常量。
