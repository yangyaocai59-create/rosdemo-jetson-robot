#!/usr/bin/env bash
set -eo pipefail
task_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/tasks" && pwd)"
if [[ "${1:-}" == url ]]; then shift; set -- --show-url "$@"; fi
exec /usr/bin/python3 "$task_dir/server.py" "$@"
