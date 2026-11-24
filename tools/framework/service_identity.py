"""Service instance and startup file evidence; no deployment or restart actions."""
import copy
import os
import threading
import time
import uuid
from pathlib import Path
from framework.evidence import file_records
from framework.policy import ROOT


class ServiceIdentity:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.instance = uuid.uuid4().hex
        self.started = time.time()
        self.lock = threading.Lock()
        self.baseline, self.baseline_errors = self._read()
        self.cached = None
        self.checked_monotonic = None

    def _read(self):
        names = ['config/robot_policy.json']
        for directory in ('tools/framework', 'tools/tasks', 'tools/runtime'):
            names.extend(str(p.relative_to(self.root)) for p in (self.root / directory).glob('*.py'))
        names.extend('tools/tasks/' + name for name in ('index.html', 'task.js', 'task.css'))
        return file_records(self.root, names)

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            if self.cached is None or now - self.checked_monotonic >= 10:
                files, errors = self._read()
                changed = sorted(name for name in set(files) | set(self.baseline)
                                 if files.get(name) != self.baseline.get(name))
                self.cached = {
                    'schema_version': 1, 'instance_id': self.instance,
                    'pid': os.getpid(), 'started_unix_s': self.started,
                    'checked_unix_s': time.time(),
                    'startup_file_sha256': self.baseline,
                    'startup_read_errors': self.baseline_errors,
                    'current_read_errors': errors, 'changed_files': changed,
                    'comparison': 'incomplete' if errors or self.baseline_errors else 'changed' if changed else 'unchanged',
                    'scope': 'task_web_service_startup_files_only',
                    'loaded_python_bytecode_verified': False,
                    'child_process_versions_verified': False,
                    'automatic_restart': False,
                }
                self.checked_monotonic = now
            return copy.deepcopy(self.cached)
