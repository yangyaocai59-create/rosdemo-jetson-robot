# STM32 IMU bias Flash 持久化实板验收记录

日期：2026-09-26  
固件源码交付目录：`/home/yang/Project/rosDemo2`  
目标固件：`0.13.1-stage13-imu-bias-flash`

## 1. 静态交付核对

- 新增 `Application/Storage/imu_bias_storage.c/.h`；
- 应用链接区限制为 `0x08000000..0x080BFFFF`；
- Sector 10/A 为 `0x080C0000..0x080DFFFF`；
- Sector 11/B 为 `0x080E0000..0x080FFFFF`；
- 记录包含 magic、格式版本、长度、sequence、IMU identity、三轴 raw bias、
  校准温度、CRC-32/IEEE 和最后写入的 commit marker；
- 使用两个扇区交替追加，不在运行期间擦除扇区；
- Debug HEX 的最高数据地址为 `0x080262D7`，未进入两个保留扇区；
- `Tools/usb_cdc_test.py --self-test` 通过；
- Debug ELF 中固件身份为 `0.13.1-stage13-imu-bias-flash`。

本次核对发现 `build/Release/rosDemo.hex` 仍是 2026-09-23 的
`0.10.2-stage10c`，不包含持久化功能。实板联调使用新 Debug 固件；当前旧
Release 文件不得用于最终烧录。固件开发者仍需 clean build 并交付新的
0.13.1 Release 产物。

## 2. 显式校准和保存

烧录后，底盘保持静止且未发送运动命令。ROS2 调用：

```bash
ros2 service call /rosdemo_base_driver/calibrate_imu std_srvs/srv/Trigger '{}'
```

返回：

```text
success=True
IMU calibration succeeded; motion remains inhibited until a fresh cmd_vel
```

校准后确认：

- IMU READY、valid、initialized；
- `gyro_bias_valid=true`；
- `calibration_result_valid=true`；
- `calibration_last_success=true`；
- 底盘始终 IDLE，请求速度和四轮速度均为零；
- USB CRC、overflow 和 TX drop 均为零。

## 3. 完全断电恢复（核心验收）

校准成功后执行：

1. 关闭底盘电池；
2. 拔掉 STM32 USB CDC 和可能反向供电的 CH340；
3. 保持完全断电至少 10 秒；
4. 重新打开电池并连接 STM32 USB CDC；
5. 不调用校准服务，不发送 `/cmd_vel`。

重新连接后观察到：

```text
state=READY
valid=true
gyro_bias_valid=true
service_initialized=true
calibration_active=false
calibration_result_valid=false
calibration_last_success=false
calibration_last_moved=false
calibration_last_range=false
```

这与 Flash 启动恢复预期的 flags `0x07` 一致：历史 bias 已恢复，但没有把
启动加载伪装成本次启动执行了一次校准。

同时确认：

- `rosdemo-localized-base.service` 保持 active；
- 生命周期驱动为 active；
- USB CDC session synchronized；
- STATUS 约 10 Hz、轮状态约 20 Hz、IMU 约 100 Hz；
- 底盘 IDLE、请求速度为零、无 runtime/controller fault；
- 没有恢复或重放断电前命令；
- 协议 CRC、长度、版本、overflow 和 drop 计数均无异常。

## 4. 恢复后静止质量

Flash 恢复后、未再次校准，实测：

- 15 秒收到 1499 个 IMU 样本，99.933 Hz；
- `angular_velocity.z` 均值 `-0.000096064 rad/s`；
- `angular_velocity.z` 标准差 `0.000599180 rad/s`；
- 15 秒原始积分航向变化 `-0.082561 deg`；
- 20 秒正式 `/odom` 收到 1001 个样本，约 50.05 Hz；
- 位置漂移 `0.000000000 m`；
- EKF 航向变化 `-0.125429 deg`。

数值与此前 MPU6050 静止基线相符，证明恢复的 bias 实际参与了角速度输出，
而不是只设置了状态位。

## 5. 结论与剩余项

核心需求“显式校准成功后，STM32 完全断电再上电可从 Flash 自动恢复有效
gyro bias”实板验收通过。ROS2 协议和驱动无需修改，日常整车上电不再需要
重复执行校准服务。

仍需固件开发者完成的新交付项：

- clean build 新的 Release 固件；
- 确认 Release ELF/启动日志版本为
  `0.13.1-stage13-imu-bias-flash`；
- 对新 Release 重新执行本记录中的断电恢复和基础安全回归；
- 发布时删除或隔离旧的 `0.10.2-stage10c` Release 文件，避免误烧录。

