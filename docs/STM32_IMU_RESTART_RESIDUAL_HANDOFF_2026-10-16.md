# STM32 MPU6500：重新校准后改善、断电恢复后残差复现

日期：2026-10-16，Asia/Shanghai。仅请求现有日志和只读分析，不修改或烧录固件。
当前停留在手动 SLAM 验收的“静止”阶段；未开始手动路线、重载定位或自主导航。

## 后续已补齐的 UART 证据（16:54）

用户接入 CH340，设备 `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`
→ `/dev/ttyUSB1`。115200/8N1 只读 15 s，收到 37077 B、392 行，应用层发送 0 B。
读到了完整新启动日志，关键原文：

```text
Reset cause = 0x00000002 (PIN RESET)
IMU bias Flash ready: MPU6500 SPI profile=0x02136185 newest=A seq=3 records=2/1
IMU gyro bias restored from Flash: raw=[-57,25,158] calibration_temp=29.10C
```

这补齐了本次新启动的最新记录身份与恢复值；没有出现新的校准或保存日志。
14 对既有 RAW/SI 低频快照的 42 个陀螺分量均与上述 bias 及当前比例计算一致，
进一步支持本次保存记录已恢复且实际用于 SI 输出，不能再只根据原 USB 缺字段猜测保存失败。
记录目录 `uart_connection_165426/`，原始 `rx.bin`、`uart.log`、`summary.json`、`parsed_imu.json`。

新证据不是之前那次 60 s 失败窗口的同步 UART：读取附近出现新 PIN RESET，
ROS 日志的 uptime 回退对应估计新启动时刻约 16:54:26.9。
用户确认没有按复位或切换供电，只插线。可能涉及串口打开时的 DTR/RTS 边沿或接线/供电影响，
具体原因未确定，不把本次新启动混写成先前那次断电的同一记录。
本机已停止重复开关 UART；后续采样前须明确这项干扰。
pySerial 官方说明：某些系统/驱动在打开串口时自动改变 DTR/RTS，预设非默认状态仍可能有毛刺：
https://pyserial.readthedocs.io/en/latest/pyserial_api.html#serial.Serial.open

重要数值口径：既有 UART 的 IMU SI 用 float→long 向零截断，USB 打包则四舍五入。
两者都是整数 mrad/s，但同一 RAW 快照的 UART 与 USB 整数不保证一致；
不可把 UART 打印较多的零当成 ROS 解码错误或误差消失。
根据恢复 bias 和 RAW 可重新计算未量化值，不需要改协议或 ROS 数据。
14 条低频快照太少，且此次读取未另行确认本体静止，不作为新的静止精度验收。

因此当前问题更新为：至少本次新启动已确认最新记录恢复并实际生效，
仍需解释重启后的残余偏置/温度/供电/安装应力与量化影响；不修改或烧录固件。
下面的“请求最小资料”中，当前启动身份及这次 15 s RAW/SI 已有，勿重复索取相同字段。

## 本轮需要解决的问题

当前固件按用户及冻结交付说明为 0.14.2-spi-mpu6500-bias-flash。
工程师之前验证的校准、Flash 保存与恢复机制作为已接受的交付证据，
不要求重做整个历史验收；这里核对的是今天重新校准后本次新记录的实际表现。

| 同一台车的阶段 | 融合 odom 偏航率 °/min | IMU 积分偏航率 °/min |
| --- | ---: | ---: |
| 紧邻校准前 10 s | -5.41909 | -5.40414 |
| 唯一一次显式校准后约 60 s | +0.05520 | +0.05446 |
| 随后第二个约 60 s | +0.00280 | +0.00421 |
| 用户完全断电再上电，不校准，约 60 s | +2.08244 | +2.07491 |

本轮工程筛查目标 |偏航率|≤1°/min，不是厂商精度承诺。
因此“当前会话校准后静止”通过，“断电后静止残差”未通过，不能继续下一阶段。
前后位置/轮速变化为零，无速度发布者、底盘故障或 IMU 读错误，
IMU 源时间戳约 100 Hz、严格递增，ROS 只按 mrad/s×0.001 转为 rad/s。
EKF 与 IMU 积分同方向且接近，没有依靠修改协方差、死区或重复扣偏置掩盖残差。

## 精确执行范围

用户明确同意后只调用一次 `/rosdemo_base_driver/calibrate_imu`，约 5 s 成功。
服务回复 success=true；IMU flags0x37。固件自行进行既有偏置应用/保存流程，
ROS 未另行写 Flash、修改/烧录固件，未发布非零运动或清故障。

随后 ROS 底盘/模型/EKF 与静止 SLAM 正常停止，串口释放。
用户确认 STM32 的 USB 和其他供电均断开、板上灯灭，再恢复供电接回。
Jetson 未重启。重启后只启动一份底盘/模型/EKF、做只读采样；SLAM 不启动。
STM32 遥测 uptime 从断电前最后 1867328 ms 变为新连接时 82718 ms，观察到新启动。
轮反馈累计计数重置属于新启动，不作为静止计数漂移。

重启后 IMU 始终 flags0x07、READY、bias_valid=true、cal_result=false、
calibration_active=false，属于正常恢复状态，ROS 正常接受。
**没有再次校准，也没有把 cal_result=0 当成失败。**
USB 不上报实际应用的 raw bias、Flash journal/sequence 或保存成功位，
因此现在不能仅凭 flags0x07 确认恢复的一定是今天最新记录，也不能据此判定保存失败。

## 温度与时间分段

校准前 10 s 温度约 29.096–29.114℃；校准后两段约 29.105–29.201℃。
重启后观察温度约 29.306–29.357℃。重启后六个 10 s 窗口的
IMU 等效偏航率约 +1.95/+2.17/+1.99/+2.18/+2.18/+1.98°/min，
没有在这 60 s 内消退至目标以内。
温度、启动偏置变化或记录选择的原因尚未区分，不能先把问题归因给某一项。
该次断电不是充分冷却后的全温区试验，不能将结果扩展为完整温漂认证。

## 请提供的最小只读资料

优先提供当前这块板今天的日志，旧交付日志仅用于参考，不要把旧验收数值代入本次。

1. 若今天唯一一次校准时有保存的 UART 日志：`IMU STATIC gyro bias raw`、
   `temp`、`IMU bias Flash saved` 的 slot/seq/address，以及保存/校验失败信息。
   若当时没录，直接说明缺失；**不要为了补日志再自动校准**。
2. 当前记录的一次完整启动日志：`IMU bias Flash ready ... newest/seq`、
   `IMU gyro bias restored from Flash: raw=[...] calibration_temp=...`，
   固件版本/Build、profile、任何恢复失败/重试。若需要重新采集启动日志，
   先准备好现有 UART 记录，再安排一次断电；不要先反复重启。
3. 同次启动后至少约 60 s 已有格式的 `IMU RAW` 和 `IMU SI` 日志：
   三轴 raw gyro、w_mrads、温度、样本计数、errors、bias 状态。
   使用固件原有低频日志，不要求增加 100 Hz 串口打印或刷调试固件。
4. 根据日志说明实际应用的 RAM bias 与最新有效 Flash 记录是否相同；
   若相同，再讨论原始静止均值在新启动时是否发生变化。
   结合现有 raw/bias 和比例，比较未取整的角速度均值与 USB 整数 mrad/s 的均值，
   区分真实剩余偏置和量化影响；无需为此改 USB 协议或 ROS 单位。

若现有接口无法取得某字段，请说明缺失；不要越过本轮边界修改固件补字段。
工程师负责下位机分析，本机只读取冻结参考源码，不改、不构建、不烧录。

## 附带证据

工作区原始目录 `logs/acceptance/manual_slam_2026-10-16_161259/`：

- `imu_calibration_once/result.json`、`samples.jsonl`、`comparison.json`：唯一一次调用与两段复测。
- `imu_calibration_once_approval.json`：用户授权范围。
- `imu_power_restore/static.json`、`static.jsonl`、`analysis.json`、`localization.log`、`manifest.json`：新启动的完整观察。
- `static_bias_layer_review.json`：恢复协议与生产 ROS 解码路径的核对范围。
- `config_snapshot/`、`software_versions.txt`、`workspace_versions.json`：配置和软件追溯。

交付说明中的 raw=[-38,2,68] 属于历史验收，不是本机今日读到的 Flash 值，
从未硬编码为 ROS 修正量。本轮完整手动建图与重载定位结论均仍为“待验收”。
