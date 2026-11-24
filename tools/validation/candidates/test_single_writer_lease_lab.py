"""Offline candidate tests; subprocesses do not load the robot stack."""
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from single_writer_lease_lab import LeaseError, SingleWriterLease


def directory(tmp_path):
    root = tmp_path / 'state'
    root.mkdir(mode=0o700)
    return root


CHILD = '''
import sys
sys.path.insert(0, sys.argv[1])
from single_writer_lease_lab import SingleWriterLease
try:
    lock = SingleWriterLease(sys.argv[2]).acquire()
except Exception as exc:
    print('DENIED ' + type(exc).__name__, flush=True)
    sys.exit(1)
print('HELD', flush=True)
sys.stdin.read(1)
'''


def child(root):
    return subprocess.Popen([sys.executable, '-c', CHILD, str(Path(__file__).resolve().parent), str(root)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_competing_process_denied_until_holder_exits(tmp_path):
    root = directory(tmp_path)
    holder = child(root)
    try:
        assert holder.stdout.readline().strip() == 'HELD'
        contender = child(root)
        try:
            assert contender.stdout.readline().startswith('DENIED')
            assert contender.wait(timeout=3) == 1
        finally:
            contender.kill() if contender.poll() is None else None
            contender.communicate(timeout=3)
        holder.kill()
        holder.communicate(timeout=3)
        with SingleWriterLease(root) as lease:
            lease.check()
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.communicate(timeout=3)


def test_two_instances_cannot_hold_same_inode(tmp_path):
    root = directory(tmp_path)
    with SingleWriterLease(root):
        with pytest.raises(BlockingIOError):
            SingleWriterLease(root).acquire()
    with SingleWriterLease(root):
        pass
    assert (root / 'manager_writer.lock').exists()


def test_fork_child_can_keep_lease_after_parent_exits(tmp_path):
    root = directory(tmp_path)
    script = '''
import os, sys
sys.path.insert(0, sys.argv[1])
from single_writer_lease_lab import SingleWriterLease
lease = SingleWriterLease(sys.argv[2]).acquire()
pid = os.fork()
if pid == 0:
    sys.stdin.read(1)
    os._exit(0)
print('FORKED', flush=True)
os._exit(0)
'''
    parent = subprocess.Popen([sys.executable, '-c', script, str(Path(__file__).resolve().parent), str(root)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert parent.stdout.readline().strip() == 'FORKED'
        assert parent.wait(timeout=3) == 0
        with pytest.raises(BlockingIOError):
            SingleWriterLease(root).acquire()
        parent.stdin.write('x')
        parent.stdin.flush()
        parent.stdin.close()
        deadline = time.monotonic() + 3
        while True:
            try:
                lease = SingleWriterLease(root).acquire()
                lease.close()
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.01)
    finally:
        if parent.stdin and not parent.stdin.closed:
            parent.stdin.close()
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=3)
        if parent.stdout:
            parent.stdout.close()
        if parent.stderr:
            parent.stderr.close()


def test_symlink_file_and_directory_components_rejected(tmp_path):
    root = directory(tmp_path)
    target = tmp_path / 'target'
    target.write_text('unchanged')
    (root / 'manager_writer.lock').symlink_to(target)
    with pytest.raises(OSError):
        SingleWriterLease(root).acquire()
    assert target.read_text() == 'unchanged'
    alias = tmp_path / 'alias'
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(OSError):
        SingleWriterLease(alias).acquire()


def test_hardlinked_lock_and_unsafe_directory_rejected(tmp_path):
    root = directory(tmp_path)
    external = tmp_path / 'external'
    external.write_text('keep')
    os.link(external, root / 'manager_writer.lock')
    with pytest.raises(LeaseError):
        SingleWriterLease(root).acquire()
    assert external.read_text() == 'keep'
    (root / 'manager_writer.lock').unlink()
    root.chmod(0o777)
    with pytest.raises(LeaseError):
        SingleWriterLease(root).acquire()


def test_replaced_lock_is_detectable_but_does_not_keep_second_out(tmp_path):
    root = directory(tmp_path)
    with SingleWriterLease(root) as old:
        lockpath = root / 'manager_writer.lock'
        lockpath.unlink()
        # Explicitly document the limitation: a new inode has a new flock.
        with SingleWriterLease(root) as new:
            new.check()
            with pytest.raises(LeaseError):
                old.check()


def test_directory_replaced_or_missing_invalidates_holder(tmp_path):
    root = directory(tmp_path)
    with SingleWriterLease(root) as lease:
        root.rename(tmp_path / 'old-state')
        root.mkdir(mode=0o700)
        with pytest.raises(LeaseError):
            lease.check()
    with SingleWriterLease(root) as lease:
        (root / 'manager_writer.lock').unlink()
        with pytest.raises(LeaseError):
            lease.check()


def test_reject_relative_directory_and_traversal_names(tmp_path):
    with pytest.raises(LeaseError):
        SingleWriterLease('relative').acquire()
    with pytest.raises(LeaseError):
        SingleWriterLease(tmp_path, '../escape')
