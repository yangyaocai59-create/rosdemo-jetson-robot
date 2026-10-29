#!/usr/bin/env bash
# Configure only the dedicated PC <-> Jetson Ethernet link. Wi-Fi stays up.
set -euo pipefail

direct_role="${1:-}"
if [[ "$direct_role" != pc && "$direct_role" != jetson ]]; then
  echo "用法：bash $0 pc|jetson [--interface 网口名] [--print-plan]" >&2
  exit 2
fi
shift
direct_iface=""
direct_print_only=false
while (($#)); do
  case "$1" in
    --interface) direct_iface="${2:?需要网口名}"; shift 2 ;;
    --print-plan) direct_print_only=true; shift ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done
if [[ "$direct_role" == pc && "$(uname -m)" == aarch64 ]]; then
  echo 'pc 角色请在 PC 本地终端执行；Jetson 上应使用 jetson 角色。' >&2
  exit 1
fi
if [[ "$direct_role" == jetson && "$(uname -m)" != aarch64 ]]; then
  echo 'jetson 角色请在 Jetson 终端执行。' >&2
  exit 1
fi
for direct_command in nmcli ip /usr/bin/python3; do
  command -v "$direct_command" >/dev/null || {
    echo "缺少命令：$direct_command" >&2; exit 1;
  }
done
if [[ -z "$direct_iface" ]]; then
  if [[ "$direct_role" == jetson ]]; then
    direct_iface=enP8p1s0
  else
    direct_candidates=()
    direct_carriers=()
    for direct_path in /sys/class/net/*; do
      [[ -e "$direct_path/device" && ! -d "$direct_path/wireless" ]] || continue
      [[ "$(cat "$direct_path/type")" == 1 ]] || continue
      direct_candidates+=("${direct_path##*/}")
      if [[ "$(cat "$direct_path/carrier" 2>/dev/null || true)" == 1 ]]; then
        direct_carriers+=("${direct_path##*/}")
      fi
    done
    if ((${#direct_candidates[@]}==1)); then
      direct_iface="${direct_candidates[0]}"
    elif ((${#direct_carriers[@]}==1)); then
      direct_iface="${direct_carriers[0]}"
    else
      echo '未找到唯一物理有线网口，请提供 nmcli device status 输出，或用 --interface 指定。' >&2
      nmcli device status
      exit 1
    fi
  fi
fi
[[ -e "/sys/class/net/$direct_iface/device" && ! -d "/sys/class/net/$direct_iface/wireless" ]] || {
  echo "不是物理有线网口：$direct_iface" >&2; exit 1;
}
[[ "$(cat "/sys/class/net/$direct_iface/type")" == 1 ]] || exit 1
direct_profile="rosdemo-direct-$direct_role"
if [[ "$direct_role" == jetson ]]; then
  direct_address=192.168.77.3/24
  direct_peer=192.168.77.2
else
  direct_address=192.168.77.2/24
  direct_peer=192.168.77.3
fi

# Stop on an overlapping existing route, or an already-used Ethernet address.
/usr/bin/python3 - "$direct_iface" "$direct_address" <<'PY'
import ipaddress,json,subprocess,sys
iface,address=sys.argv[1:]
target=ipaddress.ip_interface(address).network
routes=json.loads(subprocess.check_output(['ip','-j','-4','route','show','table','main']))
for r in routes:
    if r.get('dst')=='default' or r.get('dev')==iface or 'dst' not in r:continue
    if ipaddress.ip_network(r['dst'],strict=False).overlaps(target):
        raise SystemExit('直连网段与现有路由冲突，尚未修改网络：'+str(r))
links=json.loads(subprocess.check_output(['ip','-j','-4','address','show','dev',iface]))
for item in links:
    for a in item.get('addr_info',[]):
        current=ipaddress.ip_address(a['local'])
        if not current.is_link_local and str(current)!=address.split('/')[0]:
            raise SystemExit('该有线网口已有其他 IPv4 地址，尚未修改：'+str(current))
PY

echo "角色=$direct_role 网口=$direct_iface 地址=$direct_address 对端=$direct_peer"
echo "配置=$direct_profile；无默认网关、无 DNS；Wi-Fi 保持连接。"
if "$direct_print_only"; then
  echo '仅打印计划，未修改网络。'
  exit 0
fi
if [[ "$(cat "/sys/class/net/$direct_iface/carrier" 2>/dev/null || true)" != 1 ]]; then
  echo '尚未检测到网线链路；请先将 PC 和 Jetson 用网线连接，再执行。未修改网络。' >&2
  exit 1
fi
if nmcli -g connection.id connection show "$direct_profile" >/dev/null 2>&1; then
  direct_old_iface="$(nmcli -g connection.interface-name connection show "$direct_profile")"
  direct_old_address="$(nmcli -g ipv4.addresses connection show "$direct_profile")"
  if [[ "$direct_old_iface" != "$direct_iface" || "$direct_old_address" != "$direct_address" ]]; then
    echo "同名配置内容不同，未覆盖：$direct_profile" >&2
    exit 1
  fi
  direct_exists=true
else
  direct_exists=false
fi
if ((EUID==0)); then
  direct_nmcli=(nmcli)
else
  echo '以下设置需要本机 sudo 密码。'
  sudo -v
  direct_nmcli=(sudo nmcli)
fi
if "$direct_exists"; then
  "${direct_nmcli[@]}" connection modify "$direct_profile" \
    connection.autoconnect no ipv4.method manual ipv4.addresses "$direct_address" \
    ipv4.gateway '' ipv4.dns '' ipv4.routes '' ipv4.never-default yes \
    ipv4.route-metric 100 ipv6.method disabled
else
  "${direct_nmcli[@]}" connection add type ethernet ifname "$direct_iface" \
    con-name "$direct_profile" connection.autoconnect no \
    ipv4.method manual ipv4.addresses "$direct_address" ipv4.never-default yes \
    ipv4.route-metric 100 ipv6.method disabled
fi
"${direct_nmcli[@]}" --wait 15 connection up "$direct_profile" ifname "$direct_iface"
ip -br address show dev "$direct_iface"
ip -4 route show default
if ping -c 3 -W 1 "$direct_peer"; then
  echo '直连对端已可达。'
else
  echo '本端地址已配置；等待另一端完成同样配置后再验证对端。'
fi
