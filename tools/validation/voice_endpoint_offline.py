#!/usr/bin/env python3
"""Run fixed VAD/file-fixture tests in the existing dedicated voice environment."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    path=ROOT/'tools/voice/tests/test_endpoint.py'
    spec=importlib.util.spec_from_file_location('offline_voice_endpoint_tests',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    suite=unittest.defaultTestLoader.loadTestsFromModule(module)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    report=dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),
                interpreter=sys.executable,microphone_opened=False,motion_submitted=False)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    return 0 if result.wasSuccessful() and not result.skipped else 1


if __name__=='__main__':raise SystemExit(main())
