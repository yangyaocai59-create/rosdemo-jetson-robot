# Jetson Wi-Fi 禁用省电的持久配置

2026-10-23，用户在Jetson终端完成管理员命令，随后本机查询确认：

- 接口：`wlP1p1s0`。
- 当前连接：`Redmi 9A`，UUID `075f8683-e242-46a4-adcb-4190bc660b87`。
- `connection.autoconnect=yes`。
- `802-11-wireless.powersave=2 (disable)`，已保存到此连接配置。
- 当前内核状态：`Power save: off`。

```bash
sudo nmcli connection modify uuid 075f8683-e242-46a4-adcb-4190bc660b87 802-11-wireless.powersave 2
nmcli -g 802-11-wireless.powersave connection show uuid 075f8683-e242-46a4-adcb-4190bc660b87
iw dev wlP1p1s0 get power_save
```

NetworkManager在下次激活该连接时应用禁用省电；这是连接配置持久化，不需要另建开机服务。[NetworkManager官方属性说明](https://networkmanager.dev/docs/api/latest/settings-802-11-wireless.html)。本次验证了配置保存和当前off状态，尚未为此再次重启硬件。

作用范围是该Wi-Fi连接；更换为另一连接配置时需另行核对。没有配置底盘、SLAM、Nav2或自动探索开机运行。

配置前后查询记录：`logs/exploration/setup_20261023_184336/mapper_runtime_fix_20261023/wifi_profile_before.txt`和`wifi_profile_after.txt`。非交互nmcli曾返回Insufficient privileges，由用户在本机执行sudo后成功。

2026-10-24 补充：整机重启后，未再次运行关闭省电命令，实测 `Power save: off`，连接属性仍为 `disable`，已完成跨重启验证。
