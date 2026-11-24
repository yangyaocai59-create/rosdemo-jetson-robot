"""Freeze inventory logic against disposable files only; no robot services."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import foundation


@pytest.fixture
def source_tree(tmp_path):
    for name in foundation.SOURCE_GROUPS:
        (tmp_path/name).mkdir(parents=True)
    for name in foundation.SOURCE_FIXED:
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text('baseline\n')
    (tmp_path/'tools/tasks/tests').mkdir()
    (tmp_path/'tools/tasks/tests/test_existing.py').write_text('assert True\n')
    (tmp_path/'tools/framework/existing.py').write_text('value = 1\n')
    return tmp_path


def test_complete_inventory_catches_new_deleted_and_modified_paths(source_tree):
    before,errors=foundation.source_inventory(source_tree)
    assert not errors
    (source_tree/'tools/tasks/tests/test_new.py').write_text('assert True\n')
    (source_tree/'tools/tasks/tests/test_existing.py').unlink()
    (source_tree/'tools/framework/existing.py').write_text('value = 2\n')
    after,errors=foundation.source_inventory(source_tree)
    result=foundation.compare_inventories(before,after,after_errors=errors)
    assert result['status']=='failed'
    assert result['added_paths']==['tools/tasks/tests/test_new.py']
    assert result['removed_paths']==['tools/tasks/tests/test_existing.py']
    assert result['modified_paths']==['tools/framework/existing.py']


def test_added_source_and_new_subdirectory_are_in_scope(source_tree):
    before,errors=foundation.source_inventory(source_tree)
    nested=source_tree/'tools/runtime/new_package';nested.mkdir()
    (nested/'new.py').write_text('x = 1\n')
    after,after_errors=foundation.source_inventory(source_tree)
    result=foundation.compare_inventories(before,after,errors,after_errors)
    assert result['added_paths']==['tools/runtime/new_package/new.py'] and result['status']=='failed'


def test_unchanged_full_inventory_passes_and_tracks_shell_entrypoints(source_tree):
    before,errors=foundation.source_inventory(source_tree)
    after,after_errors=foundation.source_inventory(source_tree)
    assert 'tools/runtime.sh' in before and 'tools/object_search.sh' in before
    assert foundation.compare_inventories(before,after,errors,after_errors)['status']=='passed'
    (source_tree/'tools/runtime.sh').write_text('changed\n')
    after,after_errors=foundation.source_inventory(source_tree)
    assert foundation.compare_inventories(before,after,errors,after_errors)['modified_paths']==['tools/runtime.sh']


def test_missing_required_file_before_and_after_never_passes(source_tree):
    (source_tree/'config/robot_policy.json').unlink()
    before,errors=foundation.source_inventory(source_tree)
    after,after_errors=foundation.source_inventory(source_tree)
    result=foundation.compare_inventories(before,after,errors,after_errors)
    assert result['status']=='failed'
    assert 'config/robot_policy.json' in result['inventory_errors']['before']


def test_missing_group_is_not_an_unchanged_empty_inventory(source_tree):
    before,errors=foundation.source_inventory(source_tree)
    (source_tree/'tools/runtime').rmdir()
    after,after_errors=foundation.source_inventory(source_tree)
    assert foundation.compare_inventories(before,after,errors,after_errors)['status']=='failed'
    assert 'tools/runtime' in after_errors


def test_unreadable_file_does_not_silently_pass(source_tree,monkeypatch):
    before,errors=foundation.source_inventory(source_tree)
    original=Path.read_bytes
    def read(path):
        if path.name=='existing.py':raise PermissionError('test')
        return original(path)
    monkeypatch.setattr(Path,'read_bytes',read)
    after,after_errors=foundation.source_inventory(source_tree)
    result=foundation.compare_inventories(before,after,errors,after_errors)
    assert result['status']=='failed'
    assert result['inventory_errors']['after']['tools/framework/existing.py']=='PermissionError'
