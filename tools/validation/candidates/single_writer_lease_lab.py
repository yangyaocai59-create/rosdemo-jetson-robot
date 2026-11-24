"""EXPERIMENT: local single-writer lease. Not used by robot services.

Cooperating processes must hold the same lease for their entire lifetime.  A
check can detect a replaced path, but an advisory lock cannot prevent a process
with directory write access from replacing the inode between check and use.
Never treat this candidate as process-independent motion ownership or stop proof.
"""
import fcntl
import os
import stat
from pathlib import Path


class LeaseError(RuntimeError):
    pass


def _directory(path):
    """Walk an absolute path without following symlinks in any component."""
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise LeaseError('directory must be an absolute, normalized path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _identity(value):
    return value.st_dev, value.st_ino


class SingleWriterLease:
    def __init__(self, directory, name='manager_writer.lock'):
        if not isinstance(name, str) or not name or name in ('.', '..') or '/' in name or '\0' in name:
            raise LeaseError('invalid lock name')
        self.directory, self.name = Path(directory), name
        self.dir_fd = self.lock_fd = None

    def acquire(self):
        if self.lock_fd is not None:
            raise LeaseError('lease already acquired')
        try:
            self.dir_fd = _directory(self.directory)
            directory = os.fstat(self.dir_fd)
            if directory.st_uid != os.geteuid() or directory.st_mode & 0o022:
                raise LeaseError('directory must be owned by this user and not writable by group or others')
            self.lock_fd = os.open(self.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                                   0o600, dir_fd=self.dir_fd)
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.check()
            return self
        except BaseException:
            self.close()
            raise

    def check(self):
        if self.lock_fd is None or self.dir_fd is None:
            raise LeaseError('lease is not held')
        try:
            held = os.fstat(self.lock_fd)
            entry = os.stat(self.name, dir_fd=self.dir_fd, follow_symlinks=False)
            if (not stat.S_ISREG(held.st_mode) or held.st_nlink != 1 or held.st_uid != os.geteuid()
                    or held.st_mode & 0o022 or _identity(held) != _identity(entry)):
                raise LeaseError('lock file changed or is not private regular file')
            current_dir_fd = _directory(self.directory)
            try:
                if _identity(os.fstat(self.dir_fd)) != _identity(os.fstat(current_dir_fd)):
                    raise LeaseError('lock directory changed')
            finally:
                os.close(current_dir_fd)
        except OSError as exc:
            raise LeaseError('cannot verify lease path') from exc

    def close(self):
        # Never unlink the lock file: unlink/recreate admits another inode.
        if self.lock_fd is not None:
            os.close(self.lock_fd)
            self.lock_fd = None
        if self.dir_fd is not None:
            os.close(self.dir_fd)
            self.dir_fd = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.close()
