#!/usr/bin/env python3
"""Explicit offline DOM/network mocks; does not contact the robot service."""
import argparse,subprocess,tempfile
from pathlib import Path

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true');args=parser.parse_args()
 if not args.run:
  print('未运行。允许离线验证后使用 --run；只模拟DOM与网络。');return 0
 root=Path(__file__).resolve().parents[2]
 harness=(root/'tools/validation/tests/task_ui_state.js').read_text()
 source=(root/'tools/tasks/task.js').read_text()
 with tempfile.TemporaryDirectory(prefix='robot-ui-offline-') as folder:
  path=Path(folder)/'combined.js';path.write_text(harness.replace('/* APP_SOURCE */',source))
  return subprocess.run(['gjs',str(path)],timeout=20).returncode
if __name__=='__main__':raise SystemExit(main())
