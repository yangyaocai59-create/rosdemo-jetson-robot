#!/usr/bin/env python3
"""Read-only source inventory, including untracked files; not runtime proof.

Files are inventoried using Git's tracked/untracked listing, with a strict
source-file allowlist. No file contents, runtime state, tokens, maps or models
are copied into the report. Creating a requested report is the only write.
"""
import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED_ROOTS = frozenset(('src', 'tools', 'config', 'deploy', 'docs', 'dependencies', 'patches'))
ALLOWED_SUFFIXES = frozenset((
    '.py', '.json', '.md', '.xacro', '.yaml', '.yml', '.xml', '.sh', '.cpp', '.hpp',
    '.h', '.c', '.js', '.css', '.html', '.action', '.msg', '.srv', '.rviz', '.cfg',
    '.ini', '.cmake', '.txt', '.rst', '.urdf', '.patch', '.service', '.repos'))
ALLOWED_ROOT_FILES = frozenset(('README.md', 'CMakeLists.txt', 'package.xml', '.gitignore',
                                'LICENSE', 'COPYING', 'NOTICE'))
MAX_FILE_BYTES = 8 * 1024 * 1024


def _git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL, timeout=15)


def _eligible(name):
    p = Path(name)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        return False
    if len(p.parts) == 1:
        return name in ALLOWED_ROOT_FILES
    if p.parts[0] not in ALLOWED_ROOTS:
        return False
    if any(part in ('.git', '__pycache__', 'logs', 'log', 'build', 'install', 'models') for part in p.parts):
        return False
    if p.name in ('access_token', '.env') or p.name.startswith('.env.'):
        return False
    if p.name in ('LICENSE', 'COPYING', 'NOTICE'):
        return True
    if p.name in ('COLCON_IGNORE','AMENT_IGNORE','CATKIN_IGNORE'):
        return True
    # ament_python package markers have no extension but are required to
    # reconstruct a buildable source snapshot. Limit to the exact package
    # name/layout rather than allowing arbitrary extensionless files.
    if len(p.parts) == 4 and p.parts[0] == 'src' and p.parts[2] == 'resource' and p.parts[3] == p.parts[1]:
        return True
    return p.suffix.lower() in ALLOWED_SUFFIXES or p.name in ('CMakeLists.txt', 'package.xml')


def collect(root=ROOT):
    root = Path(root).resolve()
    names = _git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split(b'\0')
    files, errors, skipped = {}, {}, 0
    for raw in sorted(set(names)):
        if not raw:
            continue
        name = raw.decode('utf-8', errors='surrogateescape')
        if not _eligible(name):
            skipped += 1
            continue
        path = root / name
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                errors[name] = 'symlink_or_outside_root'
                continue
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                errors[name] = 'file_too_large'
                continue
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(65536), b''):
                    digest.update(block)
            files[name] = {'sha256': digest.hexdigest(), 'bytes': size}
        except FileNotFoundError:
            errors[name] = 'missing_or_deleted'
        except OSError as exc:
            errors[name] = type(exc).__name__
    status = _git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    return {
        'schema_version': 1,
        'created_unix_s': time.time(),
        'git_head': _git(root, 'rev-parse', 'HEAD').decode().strip(),
        'working_tree_dirty': bool(status),
        'python_version': platform.python_version(),
        'files': files,
        'file_read_errors': errors,
        'skipped_non_source_count': skipped,
        'scope': 'allowlisted workspace source, including untracked files; not a backup',
        'runtime_loaded_verified': False,
        'firmware_version': 'not_queried',
        'motion_submitted': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new report path; existing files are not overwritten')
    args = parser.parse_args()
    result = collect()
    data = json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False) + '\n'
    with args.output.expanduser().open('x', encoding='utf-8') as stream:
        stream.write(data)
    print(args.output)
    print('文件数:', len(result['files']), '读取异常:', len(result['file_read_errors']), '；未检查运行时或固件。')
    return int(bool(result['file_read_errors']))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, subprocess.SubprocessError) as exc:
        print('基线未完成:', type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
