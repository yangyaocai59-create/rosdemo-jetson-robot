from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.mapping_result import mapping_terminal,mapping_progress
from framework.result_contract import validate_terminal,normalize
from framework.executor_status import inspect_status


def test_task_only_result_is_compatible_without_claiming_its_own_group_gone():
    raw=dict(task_id='map',state='PARTIAL',saved=True,mapping_complete=False,
        stopped_verified=True,handoff_verified=True,return_state='SUCCEEDED',last_save={'map_prefix':'/map'})
    result=mapping_terminal(raw,task_id='map',session_directory='/session')
    assert validate_terminal(result,'map')==result and 'process_cleanup' not in result
    assert normalize(result,'map_room')['failure']['code']=='MAP_PARTIAL'
    assert result['mapping_result']==raw and result['mapping_result'] is not raw


def test_missing_feedback_and_cancel_or_cleanup_failure_never_becomes_success():
    result=mapping_terminal({},task_id='map',session_directory='/session',cancelled=True)
    assert result['stopped_verified'] is False and result['returned'] is False
    assert result['cleanup_errors'] and result['cancelled'] is True
    raw=dict(saved=True,stopped_verified=True,handoff_verified=True,return_state='SUCCEEDED')
    result=mapping_terminal(raw,task_id='map',session_directory='/session',
        cleanup_errors=[dict(step='destroy',error='failed')])
    assert normalize(result,'map_room')['failure']['code']=='HANDOFF_UNCONFIRMED'


@pytest.mark.parametrize('bad',[{'task_id':'old'},{'saved':1},{'stopped_verified':'yes'}])
def test_mismatched_or_untyped_evidence_refused(bad):
    with pytest.raises(ValueError):mapping_terminal(bad,task_id='map',session_directory='/session')


def test_progress_is_current_task_display_not_stop_evidence():
    value=mapping_progress(dict(state='STOPPING'),'map')
    assert inspect_status(value,'map')['valid'] is True
    assert value['state']=='stopping' and value['stop_verified'] is False
