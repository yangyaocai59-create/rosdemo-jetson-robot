"""Temporary state roots only; no deployed service or robot access."""
import os
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.state_writer_lease import StateWriterLease,StateWriterConflict


def test_duplicate_writer_rejected_and_lock_is_never_truncated_or_deleted(tmp_path):
    path=tmp_path/'server.lock';path.write_text('keep existing evidence')
    first=StateWriterLease(tmp_path)
    try:
        with pytest.raises(BlockingIOError):StateWriterLease(tmp_path)
        assert path.read_text()=='keep existing evidence'
        first.verify()
    finally:first.close()
    second=StateWriterLease(tmp_path);second.close()
    assert path.read_text()=='keep existing evidence'


@pytest.mark.parametrize('damage',['symlink','hardlink','world_writable'])
def test_unsafe_existing_lock_is_rejected(tmp_path,damage):
    root=tmp_path/'state';root.mkdir()
    target=tmp_path/'target';target.write_text('preserve')
    lock=root/'server.lock'
    if damage=='symlink':lock.symlink_to(target)
    elif damage=='hardlink':os.link(target,lock)
    else:lock.write_text('preserve');lock.chmod(0o666)
    with pytest.raises((OSError,StateWriterConflict)):StateWriterLease(root)
    assert target.read_text()=='preserve'


@pytest.mark.parametrize('damage',['lock','directory'])
def test_replacement_invalidates_held_lease(tmp_path,damage):
    root=tmp_path/'state';root.mkdir();lease=StateWriterLease(root)
    try:
        if damage=='lock':
            (root/'server.lock').unlink();(root/'server.lock').touch()
        else:
            root.rename(tmp_path/'original');root.mkdir();(root/'server.lock').touch()
        with pytest.raises(StateWriterConflict):lease.verify()
    finally:lease.close()


def test_failed_verifier_prevents_task_start_and_state_write(tmp_path):
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tasks'))
    from task_manager import Manager
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry',
                    spawn=lambda *a,**kw:pytest.fail('must not spawn'))
    def fail():raise StateWriterConflict('replaced')
    manager.writer_verifier=fail
    with pytest.raises(StateWriterConflict):manager.start({'task':'find_bottle','allow_motion':True,'request_id':'blocked-start'})
    with pytest.raises(StateWriterConflict):manager._save()
    with pytest.raises(StateWriterConflict):manager._event('task_started','blocked')
    assert not (tmp_path/'state/manager.json').exists()
    assert not (tmp_path/'state/events.jsonl').exists()
