#!/usr/bin/env bash
set -eo pipefail
runtime_tools="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-help}" in
 serve) shift; exec bash "$runtime_tools/task_web.sh" "$@" ;;
 url) exec bash "$runtime_tools/task_web.sh" url ;;
 report) shift; exec /usr/bin/python3 "$runtime_tools/runtime/report.py" "$@" ;;
 task) shift; exec /usr/bin/python3 "$runtime_tools/runtime/task_client.py" "$@" ;;
 status|mode|check) exec /usr/bin/python3 "$runtime_tools/runtime/client.py" "$@" ;;
 *) echo 'Usage: runtime.sh serve | url | status | report [--output FILE] | mode {standby|maintenance|mapping|localization|search} | check [find_bottle|map_room|return_home] | task {map|find|cancel|request-status}'
    echo 'mode只准备服务，定位导航以暂停状态启动；建图/寻物需在网页另行确认任务。' ;;
esac
