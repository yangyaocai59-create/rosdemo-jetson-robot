from pathlib import Path
import sys
import copy
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.result_contract import validate_terminal,cleanup_incomplete
from tasks.mapping_process import finish_mapping_child


def evidence():
    return dict(schema_version=1,scope='registered_mapping_launch_group_only',created=True,
                leader_exited=True,process_group_gone=True,cleanup_verified=True,
                signals_sent=[2,15],reason_code=None,stopped_verified=None)


def test_process_cleanup_is_a_separate_versioned_fact():
    row=dict(stopped_verified=True,cleanup_errors=[],process_cleanup=evidence())
    assert validate_terminal(row) is row and not cleanup_incomplete(row)
    no_child=finish_mapping_child(None)
    assert validate_terminal(dict(stopped_verified=False,process_cleanup=no_child))


@pytest.mark.parametrize('field,value',[
    ('schema_version',True),('scope','all_robot_processes'),('created',1),
    ('leader_exited',1),('process_group_gone',None),('cleanup_verified',1),
    ('stopped_verified',True),('signals_sent',[15]),('signals_sent',[9]),
    ('signals_sent',[True]),('reason_code','unexpected')])
def test_invalid_or_overstated_group_receipt_cannot_authorize_release(field,value):
    receipt=copy.deepcopy(evidence());receipt[field]=value
    row=dict(stopped_verified=True,cleanup_errors=[],process_cleanup=receipt)
    with pytest.raises(ValueError):validate_terminal(row)
    assert cleanup_incomplete(row)


def test_unconfirmed_group_requires_errors_even_when_four_wheels_are_stopped():
    receipt=evidence();receipt.update(cleanup_verified=False,process_group_gone=False,
                                     reason_code='MAPPING_PROCESS_GROUP_UNRESOLVED')
    row=dict(stopped_verified=True,cleanup_errors=[],process_cleanup=receipt)
    assert cleanup_incomplete(row)
    with pytest.raises(ValueError,match='保留占用'):validate_terminal(row)
    row['cleanup_errors']=[{'step':'mapping_process_group','error':receipt['reason_code']}]
    assert validate_terminal(row) is row and cleanup_incomplete(row)


def test_old_results_remain_legacy_and_absent_process_is_not_fake_exit():
    assert validate_terminal(dict(stopped_verified=True,cleanup_errors=[]))
    no_child=finish_mapping_child(None);no_child['leader_exited']=True
    with pytest.raises(ValueError,match='未创建'):validate_terminal(dict(process_cleanup=no_child))
