#!/usr/bin/env bash
set -eo pipefail
voice_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
exec "$voice_root/.venv-voice/bin/python" "$voice_root/tools/voice/recognize.py" "$@"
