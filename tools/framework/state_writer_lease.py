"""Cooperating single writer for one trusted local state directory.

This lease does not arbitrate different state roots, old binaries, arbitrary
ROS publishers, or a same-user process deliberately replacing its directory.
Never unlink the lock file on release. Production holds it until process exit.
"""
import fcntl
import os
from pathlib import Path
import stat


class StateWriterConflict(RuntimeError):pass


class StateWriterLease:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.directory_fd=None
        self.fd=None
        try:
            self.directory_fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC|os.O_NOFOLLOW)
            self.fd=os.open('server.lock',os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW,
                            0o600,dir_fd=self.directory_fd)
            fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.verify()
        except BaseException:
            self.close();raise

    def verify(self):
        try:
            if self.fd is None or self.directory_fd is None:raise StateWriterConflict('状态写入租约已关闭')
            directory=os.fstat(self.directory_fd)
            current=os.stat(self.root,follow_symlinks=False)
            held=os.fstat(self.fd)
            entry=os.stat('server.lock',dir_fd=self.directory_fd,follow_symlinks=False)
            if (not stat.S_ISDIR(current.st_mode) or
                (directory.st_dev,directory.st_ino)!=(current.st_dev,current.st_ino) or
                directory.st_uid!=os.getuid() or directory.st_mode & 0o002 or
                not stat.S_ISREG(held.st_mode) or not stat.S_ISREG(entry.st_mode) or
                held.st_uid!=os.getuid() or held.st_mode & 0o002 or held.st_nlink!=1 or
                (held.st_dev,held.st_ino)!=(entry.st_dev,entry.st_ino)):
                raise StateWriterConflict('状态目录或写入锁已变化，保留记录并停止新任务准入')
        except OSError as exc:raise StateWriterConflict('无法核对状态写入租约') from exc

    def close(self):
        for name in ('fd','directory_fd'):
            value=getattr(self,name,None)
            if value is not None:os.close(value);setattr(self,name,None)
