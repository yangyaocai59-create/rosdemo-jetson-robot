#!/usr/bin/env bash
set -eo pipefail
voice_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
exec /usr/bin/python3 "$voice_root/tools/voice/output.py" "$@"
