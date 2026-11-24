"""Offline candidate: durable, caller-scoped request revocation journal.

Not wired to the task manager, HTTP server, or a robot. The caller identity
MUST come from a trusted authenticator, never directly from an HTTP field.
This journal only decides admission: it neither cancels a task nor proves
that a vehicle has stopped. The preparing/running distinction is essential:
after admission, revocation also requires the existing independent cancel,
motion lease, and confirmed-stop/handoff protocols.
"""
from dataclasses import dataclass
from contextlib import closing
import hashlib
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote


_IDENTITY = re.compile(r'[A-Za-z0-9_.:@-]{1,128}\Z')
_REQUEST = re.compile(r'[A-Za-z0-9_.:-]{8,100}\Z')
_SCHEMA = 1
_APP_ID = 0x52545331


@dataclass(frozen=True)
class AuthenticatedCaller:
    """Identity supplied only by a trusted authentication boundary.

    Construction is intentionally not authentication. An adapter must derive
    this value from its validated session or principal, not caller-supplied JSON.
    """
    principal: str


def _keys(caller, request_id):
    if not isinstance(caller, AuthenticatedCaller) or not isinstance(caller.principal, str) or not _IDENTITY.fullmatch(caller.principal):
        raise ValueError('authenticated stable caller identity required')
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
        raise ValueError('invalid request identifier')
    return (hashlib.sha256(b'principal\0' + caller.principal.encode('ascii')).digest(),
            hashlib.sha256(b'request\0' + request_id.encode('ascii')).digest())


class TombstoneJournal:
    """One exclusive local SQLite file; each operation is transactional.

    Creation is explicit and exclusive. Existing files are never recreated or
    reset by open. Deletion/rollback by an OS administrator or loss of the
    underlying volume cannot be detected solely from this file; deployment
    must fence startup using an independent durable installation identity.
    """
    def __init__(self, path):
        self.path = Path(path).absolute()
        with closing(self._connect()) as db:
            self._validate(db)

    @classmethod
    def create(cls, path):
        path = Path(path).absolute()
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC
        if hasattr(os, 'O_NOFOLLOW'):
            flags |= os.O_NOFOLLOW
        fd = os.open(path, flags, 0o600)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        # An interrupted initialization leaves a file which open() rejects;
        # it must not be silently interpreted as an empty journal.
        obj = object.__new__(cls)
        obj.path = path
        with closing(obj._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute(f'PRAGMA application_id={_APP_ID}')
                db.execute(f'PRAGMA user_version={_SCHEMA}')
                db.execute("CREATE TABLE requests (principal BLOB NOT NULL, request BLOB NOT NULL, "
                           "phase TEXT NOT NULL CHECK(phase IN ('unseen','preparing','running','finished')), "
                           "revoked INTEGER NOT NULL CHECK(revoked IN (0,1)), PRIMARY KEY(principal,request)) WITHOUT ROWID")
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return cls(path)

    def _connect(self):
        # URI mode=rw is deliberate: missing file is always an error.
        db = sqlite3.connect('file:' + quote(str(self.path), safe='/') + '?mode=rw',
                             uri=True, isolation_level=None, timeout=5)
        try:
            db.execute('PRAGMA busy_timeout=5000')
            if db.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower() != 'delete':
                raise RuntimeError('journal does not support required durability')
            # EXTRA adds the directory sync for DELETE journal unlink on
            # SQLite builds which support it; do not claim durability if not.
            db.execute('PRAGMA synchronous=EXTRA')
            if db.execute('PRAGMA synchronous').fetchone()[0] != 3:
                raise RuntimeError('journal does not support EXTRA synchronization')
            return db
        except BaseException:
            db.close()
            raise

    @staticmethod
    def _validate(db):
        if (db.execute('PRAGMA application_id').fetchone()[0] != _APP_ID or
                db.execute('PRAGMA user_version').fetchone()[0] != _SCHEMA or
                db.execute('PRAGMA quick_check').fetchone()[0] != 'ok'):
            raise RuntimeError('request journal invalid; manual recovery required')
        names = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='requests'").fetchall()
        if names != [('requests',)]:
            raise RuntimeError('request journal schema unavailable')

    def _transaction(self, caller, request_id, op):
        principal, key = _keys(caller, request_id)
        db = self._connect()
        try:
            self._validate(db)
            db.execute('BEGIN IMMEDIATE')
            try:
                row = db.execute('SELECT phase,revoked FROM requests WHERE principal=? AND request=?',
                                 (principal, key)).fetchone()
                if row is not None and (row[0] not in ('unseen', 'preparing', 'running', 'finished') or type(row[1]) is not int or row[1] not in (0, 1)):
                    raise RuntimeError('request journal record invalid')
                result = op(db, principal, key, row)
                db.commit()  # do not report success before SQLite commit succeeds
                return result
            except BaseException:
                db.rollback()
                raise
        finally:
            db.close()

    def claim(self, caller, request_id):
        """Persist one admission before preparation; never re-admit an ID."""
        def op(db, principal, key, row):
            if row is None:
                db.execute("INSERT INTO requests VALUES(?,?,'preparing',0)", (principal, key))
                return 'admitted'
            return 'revoked' if row[1] else 'duplicate'
        return self._transaction(caller, request_id, op)

    def revoke(self, caller, request_id):
        """Persist first; return whether separate cancellation is required.

        For an unknown ID the resulting tombstone denies any later claim for
        that caller and ID. For preparing/running work it denies re-admission,
        but a separate cancel must still be sent and wheel-stop confirmed.
        """
        def op(db, principal, key, row):
            if row is None:
                db.execute("INSERT INTO requests VALUES(?,?,'unseen',1)", (principal, key))
                phase = 'unseen'
            else:
                phase = row[0]
                db.execute('UPDATE requests SET revoked=1 WHERE principal=? AND request=?', (principal, key))
            return {'phase': phase, 'cancel_required': phase in ('preparing', 'running'),
                    'stop_confirmed': False}
        return self._transaction(caller, request_id, op)

    def mark_running(self, caller, request_id):
        """Record state only: True is NOT an executable permit or stop lease."""
        def op(db, principal, key, row):
            if row is None or row[0] != 'preparing':
                raise ValueError('request is not preparing')
            if row[1]:
                return False
            db.execute("UPDATE requests SET phase='running' WHERE principal=? AND request=?", (principal, key))
            return True
        return self._transaction(caller, request_id, op)

    def mark_finished(self, caller, request_id):
        """Record terminal state; caller independently establishes stop proof."""
        def op(db, principal, key, row):
            if row is None or row[0] not in ('preparing', 'running', 'finished'):
                raise ValueError('unknown or unadmitted request')
            db.execute("UPDATE requests SET phase='finished' WHERE principal=? AND request=?", (principal, key))
        return self._transaction(caller, request_id, op)
