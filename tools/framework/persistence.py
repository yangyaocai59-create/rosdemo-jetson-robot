"""Durable JSON replacement for low-frequency records, not sensor streams."""
import json
import os
import tempfile
from pathlib import Path


def write_json(path, value):
    path = Path(path)
    # Serialize before creating a temporary file: invalid values leave old data intact.
    data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def append_json(path, value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n'
    # Caller serializes writers. Keep a crash-truncated tail, but start the next
    # event on its own line so one damaged record cannot swallow the next one.
    with Path(path).open('a+b') as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b'\n':
                stream.write(b'\n')
        stream.write(data.encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())
