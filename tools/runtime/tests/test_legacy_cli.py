import sys
import os
import subprocess
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from runtime import legacy_cli


def test_old_real_mapping_coordinates_preserved(monkeypatch):
    calls=[]
    monkeypatch.setattr(legacy_cli.task_client,'main',lambda args:calls.append(args) or 0)
    assert legacy_cli.main(['map','--forward','6','--left','1','--right','9','--real']) == 0
    assert calls==[['map','--mode','rectangle','--confirm','--forward','6.0','--left','1.0','--right','9.0']]
    assert legacy_cli.mapping_args(['--mode','room','--real'])==['map','--mode','room','--confirm']
    assert legacy_cli.mapping_args(['--forward','6','--right','9','--real'])[-4:]==['--left','0','--right','9.0']


def test_unsupported_or_ambiguous_options_are_never_silently_dropped():
    for args in (['--forward','6','--real'], ['--mode','room','--forward','6','--right','9','--real'],
                 ['--minutes','3','--real'], ['--no-return','--real'], ['--mode','rectangle','--real']):
        with pytest.raises(SystemExit):legacy_cli.mapping_args(args)


def test_old_search_uses_manager_and_rejects_internal_environment(monkeypatch):
    calls=[]
    monkeypatch.setattr(legacy_cli.task_client,'main',lambda args:calls.append(args) or 0)
    monkeypatch.setenv('ROSDEMO_SEARCH_TARGET','bottle')
    for key in ('ROSDEMO_SEARCH_OUTPUT','ROSDEMO_RECOVERY_RESULT','ROSDEMO_SEARCH_OPERATION'):monkeypatch.delenv(key,raising=False)
    assert legacy_cli.main(['search'])==0
    assert calls==[['find','--target','bottle','--confirm']]
    monkeypatch.setenv('ROSDEMO_SEARCH_OUTPUT','/tmp/old-path')
    with pytest.raises(SystemExit):legacy_cli.main(['search'])


def test_actual_legacy_wrappers_reject_unsupported_inputs_before_ros_or_network():
    root=Path(__file__).resolve().parents[3]
    env=os.environ.copy()
    for key in ('ROSDEMO_TASK_ID','ROSDEMO_LEGACY_MAINTENANCE','ROSDEMO_SEARCH_OUTPUT','ROSDEMO_RECOVERY_RESULT','ROSDEMO_SEARCH_OPERATION'):
        env.pop(key,None)
    for script,args in (('room_mapping.sh',['run','--minutes','3','--real']),
                        ('object_search.sh',['search','unexpected'])):
        p=subprocess.run(['bash',str(root/'tools'/script),*args],env=env,text=True,capture_output=True,timeout=3)
        assert p.returncode != 0
        assert ('unrecognized arguments' in p.stderr or '不接受额外参数' in p.stderr)
