# STM32 IMU 陀螺仪零偏 Flash 持久化改进交接文档

本文档交给 STM32 底盘固件开发者实施、测试和烧录。Ubuntu/ROS2 侧不直接
修改 STM32 工程。本任务只改进 IMU 校准值的持久化，不得改变电机控制、
运动学、安全逻辑、引脚或现有 USB CDC v1 字段定义。

本文档是在 USB 校准功能已经交付并通过 ROS2 实车验收后提出的新需求。
它仅取代旧文档 `STM32_IMU_USB_CALIBRATION_HANDOFF.md` 第 5 节中“暂不写
Flash”的建议；旧文档中的校准算法、协议、安全互锁和状态 flags 要求继续
有效。需求变化的原因是现已确认整车会每天完全断电，手工重复校准不适合
正常使用。

## 1. 改进原因

当前固件 `0.13.0-stage13-usb-imu-calibration` 已支持：

- 通过 USB CDC v1 的 `CMD_CALIBRATE_IMU (0x05)` 启动静态校准；
- 使用现有 500 样本静态检测算法计算 gyro bias；
- 通过 `IMU_STATE.flags` 报告校准过程、结果和 bias 是否有效；
- 校准期间保持电机为零并拒绝速度命令；
- ROS2 在 IMU 未校准时禁止底盘运动。

现有实现的 gyro bias 只保存在 STM32 RAM 中。仅拔掉 USB 数据线、而 STM32
继续由电池供电时，bias 不会丢失；但整车关机、STM32 断电或 MCU 复位后，
RAM 中的 bias 会丢失。

因此当前每天整车重新上电时会出现：

1. ROS2 和 USB CDC 可以自动启动并连接；
2. STM32 报告 `gyro_bias_valid = false`；
3. ROS2 的安全门拒绝 `/cmd_vel`；
4. 用户必须让底盘静止并手工调用一次校准服务；
5. 约 5 秒校准成功后才能运动。

这不是安全故障，而是日常使用和无人值守启动方面的限制。本次改进目标是
让一次成功的人工校准跨断电保存，从而使正常的整车次日上电可以直接恢复
有效 IMU bias，同时保留全部现有安全检查和显式重新校准能力。

## 2. 目标行为

### 2.1 正常首次使用

1. Flash 中没有有效记录，STM32 启动后保持 `gyro_bias_valid = false`；
2. ROS2 禁止运动，并提示需要静止校准；
3. 用户通过现有 `CMD_CALIBRATE_IMU (0x05)` 完成校准；
4. 固件先验证校准结果，再应用 bias；
5. 只有成功应用后，将完整记录原子地保存到内部 Flash；
6. `IMU_STATE.flags` 按现有协议报告成功。

### 2.2 后续整车断电再上电

1. STM32 初始化 IMU；
2. 从 Flash 读取记录并完成所有有效性检查；
3. 将保存的三轴原始 gyro bias 通过现有
   `ImuService_SetGyroBiasRaw()` 路径应用；
4. 只有读取、校验和应用全部成功后，才设置 `gyro_bias_valid = true`；
5. ROS2 看到有效状态后允许新的 `/cmd_vel`；
6. 不自动执行 500 样本校准，也不启动电机。

### 2.3 显式重新校准

用户仍可随时在满足现有安全条件时发送 `CMD_CALIBRATE_IMU (0x05)`。新的
校准只有成功时才替换 Flash 中的旧记录。移动、超范围、取消、超时、掉线
或写入失败均不得破坏此前有效的 Flash 记录。

## 3. 不变项

以下内容必须保持不变：

- USB CDC 协议版本仍为 v1；
- `CMD_CALIBRATE_IMU` 仍为 `0x05`，payload 长度仍为 0；
- `IMU_STATE` payload 长度仍为 46 B，原字段偏移不变；
- `IMU_STATE.flags` bit 0..7 的现有定义不变；
- CRC16-CCITT-FALSE、sequence、ACK 和错误码规则不变；
- 500 样本静态算法、阈值、量程、轴映射和单位不变；
- `sensor +X=forward, +Y=left, +Z=up`，左转 `wz>0`；
- 四轮速度 PI、编码器、差速运动学和 250 ms 命令超时不变；
- E-stop、Fault Manager、IWDG 和断线停车逻辑不变；
- 校准期间仍拒绝 `CMD_VELOCITY`，`CMD_STOP` 仍具有最高优先级；
- 重连后仍不得恢复或重放旧速度命令。

本功能不要求新增 USB 命令。ROS2 可继续只依赖现有
`IMU_STATE.flags` bit 1 判断 bias 是否有效。

## 4. Flash 记录建议

请为记录分配明确、不会与 bootloader、参数区或其他持久化数据重叠的 Flash
区域。具体扇区由固件开发者根据 STM32F407 的链接布局确定，不要在未核对
链接脚本和已有 Flash 使用情况时硬编码地址。

建议记录至少包含：

```c
typedef struct
{
  uint32_t magic;             /* 固定魔数 */
  uint16_t format_version;    /* 本记录格式版本 */
  uint16_t record_size;       /* 完整记录字节数 */
  uint32_t sequence;          /* 每次成功保存递增 */
  uint32_t imu_identity;      /* 型号/驱动/量程/轴映射标识 */
  int32_t gyro_bias_raw_x;
  int32_t gyro_bias_raw_y;
  int32_t gyro_bias_raw_z;
  int16_t calibration_temp_centi_c; /* 可选，校准温度 */
  uint16_t reserved;
  uint32_t crc32;             /* 除本字段外整条记录的 CRC */
} ImuBiasPersistRecord;
```

字段可按工程规范调整，但必须具备：魔数、格式版本、长度、IMU 身份、三轴
bias 和记录 CRC。所有保留字节在写入前应清零，避免未初始化数据导致 CRC
不稳定。

`imu_identity` 应随以下任一项变化而变化：

- IMU 型号，例如 MPU6050 更换为 MPU6500 或其他型号；
- 陀螺仪量程；
- 原始数据单位或缩放规则；
- 轴映射、符号或安装方向对应关系；
- bias 算法定义发生不兼容变化。

这样更换最终 IMU 或修改驱动后，旧 bias 会被自动判为无效，不会错误套用。

## 5. 可靠写入要求

### 5.1 写入时机

只允许在以下条件全部成立时写 Flash：

- 一次显式校准已完成；
- 静止性、重力、峰峰值和 bias 范围检查全部通过；
- 新 bias 已通过现有接口成功应用；
- 底盘保持 `IDLE`，所有电机输出为零；
- E-stop/Fault 状态不影响 Flash 操作的安全性。

禁止在每次采样、每次状态发布、每次启动或每次 USB 重连时写 Flash。

### 5.2 原子性和掉电保护

推荐使用 A/B 双槽记录：

1. 启动时分别验证两个槽；
2. 选择 CRC 有效且 sequence 最新的记录；
3. 更新时擦写非当前槽；
4. 写入并回读校验完整记录；
5. 校验成功后才把新槽视为有效；
6. 写入中掉电时，旧槽仍应可用。

如果工程已有经过验证的参数存储模块，应复用该模块。不得在实时 IMU、
motor、USB 或 watchdog 任务中执行长时间阻塞擦除。Flash 操作期间必须保持
现有 IWDG 监督策略有效，不能简单关闭看门狗。

### 5.3 写入失败

Flash 擦除、编程或回读 CRC 失败时：

- 不得宣称持久化成功；
- 不得损坏此前的有效槽；
- 本次 RAM bias 可以继续有效，但下一次启动必须以实际可读取记录为准；
- 应通过现有日志或 Fault/diagnostic 路径留下明确错误；
- 如果没有可用协议位报告“持久化失败”，请在交付文档中明确说明行为，
  不要擅自复用现有 `IMU_STATE.flags` 位或改变其语义。

## 6. 启动加载和校验

启动时应按以下顺序处理：

1. 初始化 Flash 参数存储；
2. 初始化并识别实际 IMU；
3. 验证记录的 magic、版本、长度、CRC 和 `imu_identity`；
4. 对三轴 bias 再做与现有算法一致的合理范围检查；
5. 通过现有 `ImuService_SetGyroBiasRaw()` 或等价唯一入口应用；
6. 确认 IMU service 已成功接受 bias；
7. 最后才设置 `gyro_bias_valid = true`。

以下任一情况必须忽略记录并保持 `gyro_bias_valid = false`：

- 空白 Flash；
- magic、版本、长度或 CRC 错误；
- `imu_identity` 不匹配；
- 任一 bias 超范围；
- IMU 初始化或应用 bias 失败；
- 存储区读错误。

无效记录不得阻止 USB、IMU 原始数据或其他底盘状态启动；它只应使运动继续
受到现有“需要有效校准”安全门约束。

## 7. 与现有校准结果 flags 的关系

启动加载历史记录不等于“刚刚执行了一次校准”。建议：

- Flash 加载成功：bit 1 `gyro bias valid = 1`；
- bit 3 `calibration active = 0`；
- bit 4..7 保持 0，因为当前启动周期尚未接受校准请求；
- 本周期通过 `CMD_CALIBRATE_IMU` 成功后，仍按现有规则设置
  bit 4、5 和 bit 1；
- 校准失败不得清除已经加载且仍有效的旧 bias；失败原因仍由 bit 4、6、7
  等现有结果位表示。

如果当前实现对失败后的 bit 1 行为另有约定，必须保证“失败不覆盖旧有效
bias”的既有要求，并在交付说明中写明状态转换。

## 8. 温度和更换 IMU

单点 bias 持久化主要解决每天断电后重复校准的问题，不代表已经完成全温度
补偿。建议记录校准温度，用于诊断；本次不要求实现温度曲线或多点补偿。

出现以下情况应重新执行静止校准并覆盖记录：

- 更换 IMU；
- 改变 IMU 安装方向或位置；
- 修改量程、轴映射、原始单位或驱动；
- 工作温度变化后静止漂移明显；
- Flash 记录校验失败；
- 固件版本明确宣布旧记录不兼容。

当前 MPU6050 未来可能更换，因此 `imu_identity` 和记录版本不可省略。持久化
当前传感器的 bias 不会妨碍以后升级；升级时让 identity 不匹配即可安全失效。

## 9. 固件验收测试

### 9.1 首次校准和保存

1. 擦除测试设备的 bias 记录区；
2. 启动后确认 bit 1 为 0，底盘不接受运动；
3. 静止发送 `CMD_CALIBRATE_IMU (0x05)`；
4. 确认 ACK、active 和成功 flags 与现有协议一致；
5. 确认只发生一次 Flash 保存，并完成回读校验；
6. 保持静止验证 gyro 输出均值接近零。

### 9.2 整车断电恢复（核心验收）

1. 完成一次成功校准并记录 bias；
2. 完全切断 STM32 电源至少 10 秒；
3. 重新上电，不发送校准命令；
4. 确认 IMU 初始化后 bit 1 自动为 1；
5. 确认应用的三轴 bias 与保存值逐字一致；
6. 确认静止 gyro 输出正常；
7. 确认 ROS2 诊断显示 `IMU READY with calibrated gyro bias`；
8. 只在安全同步完成后，用新的低速命令验证运动门可用。

### 9.3 USB 与 MCU 行为区分

- 保持电池供电，仅拔插 USB：RAM bias 保留，不写 Flash，不重新校准；
- 只重启 Jetson：STM32 bias 保留，ROS2 重连且不重放旧速度；
- 复位 STM32：从 Flash 重新加载 bias；
- 整车断电再上电：从 Flash 重新加载 bias；
- USB 重连期间底盘仍必须停车，收到新的 `/cmd_vel` 前不得运动。

### 9.4 数据损坏和不兼容

- 破坏 CRC：启动时拒绝记录，bit 1 为 0；
- 修改格式版本：拒绝记录；
- 修改 `imu_identity`：拒绝记录；
- 写入超范围 bias：拒绝记录；
- 模拟写入中掉电：旧槽仍可恢复，不能出现半条记录被接受；
- 两槽均无效：正常进入未校准状态，不死机、不阻塞 USB。

### 9.5 校准失败与 Flash 寿命

- 校准期间移动：不写 Flash，旧记录保持不变；
- bias 超范围：不写 Flash；
- STOP、USB 断线或取消：不写 Flash；
- 连续读取状态和多次重启：不得产生额外 Flash 写入；
- 重复成功校准：每次最多提交一条新记录；
- 回归验证 IWDG、Fault Manager、E-stop、250 ms 超时和断线停车。

## 10. ROS2 联调验收

ROS2 无需修改现有协议解析。烧录后将执行：

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
ros2 topic echo --once /diagnostics
```

随后进行 STM32 完全断电再上电测试。不开启校准服务时，诊断应自动恢复为：

```text
IMU READY with calibrated gyro bias
gyro_bias_valid: true
service_initialized: true
calibration_active: false
```

还将确认：底盘初始保持 IDLE、旧 `/cmd_vel` 不会恢复、`/imu/data_raw`
连续发布、EKF 正常恢复，并在人工发出新的低速命令前始终静止。

## 11. 固件开发者交付物

请提供：

- 修改后的源码提交或补丁；
- 可烧录 `.hex`，注明构建配置、日期和源码 commit；
- 实际使用的 Flash 地址/扇区及与链接布局不冲突的依据；
- 最终记录的逐字段格式、大小、版本、identity 和 CRC 定义；
- A/B 槽或其他掉电保护方案说明；
- 写入失败时的可观察行为；
- 首次校准、完全断电恢复、CRC 损坏、写入掉电和回归安全测试结果；
- 更新后的固件交接文档和必要的测试工具。

烧录交付前不得为了方便而取消 ROS2/STM32 任一侧的未校准运动安全门。
