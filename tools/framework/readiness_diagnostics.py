"""Read-only readiness evidence, never used to grant motion permission."""
import json
import os
from pathlib import Path
import tempfile


def receipt_snapshot(seen, now):
    limits = {'state': 1.6, 'scan': 1.0, 'wheels': .5, 'camera': 1.0}
    return {name: {'receive_age_s': round(now - seen[name][0], 4) if name in seen else None,
                   'fresh_limit_s': limit,
                   'received': name in seen}
            for name, limit in limits.items()}


def record_failed_check(path, value, capacity=100):
    """Keep a small local history with no message bodies or credentials."""
    if not isinstance(value, dict) or value.get('ready') is not False:
        return
    if type(capacity) is not int or not 1 <= capacity <= 1000:
        return
    row = {key: value.get(key) for key in
           ('task', 'checked_unix_s', 'issues', 'receipt_at_gate', 'tf_diagnostic')}
    path = Path(path)
    try:
        try:
            rows = json.loads(path.read_text())
            if not isinstance(rows, list):
                return  # Preserve damaged evidence for inspection.
        except FileNotFoundError:
            rows = []
        except (OSError, ValueError):
            return  # Never replace an unreadable or corrupt history.
        rows = (rows + [row])[-capacity:]
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix='.readiness-', dir=path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as out:
                json.dump(rows, out, ensure_ascii=False, allow_nan=False)
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    except (OSError, ValueError, TypeError):
        # Diagnostic storage cannot change readiness or permit a launch.
        return
