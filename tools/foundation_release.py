#!/usr/bin/env python3
"""Explicit release inspection, source packaging and rollback planning. No services."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from framework.release_manifest import package_source, verify_tree, rollback_plan
from validation.release_inventory import collect
from framework.installed_release import attest_install,verify_install,save_manifest
from framework.frozen_build import build_plan,build_frozen_release,inspect_built_release
from framework.frozen_dependencies import stage_dependencies

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='operation', required=True)
    q = sub.add_parser('inspect'); q.add_argument('--release', type=Path, required=True)
    q = sub.add_parser('prepare'); q.add_argument('--output', type=Path, required=True)
    q = sub.add_parser('activate'); q.add_argument('--release', type=Path, required=True)
    q = sub.add_parser('attest-install');q.add_argument('--install',type=Path,required=True)
    q.add_argument('--source-manifest',type=Path,required=True);q.add_argument('--output',type=Path,required=True)
    q.add_argument('--packages',nargs='+',required=True)
    q = sub.add_parser('inspect-install');q.add_argument('--manifest',type=Path,required=True)
    q = sub.add_parser('build-frozen');q.add_argument('--release',type=Path,required=True)
    q.add_argument('--run',action='store_true');q.add_argument('--timeout',type=float,default=600.)
    q = sub.add_parser('inspect-frozen-build');q.add_argument('--release',type=Path,required=True)
    q = sub.add_parser('stage-dependencies');q.add_argument('--release',type=Path,required=True)
    q.add_argument('--cache-root',type=Path,required=True)
    q = sub.add_parser('rollback-plan')
    q.add_argument('--current', type=Path, required=True); q.add_argument('--target', type=Path, required=True)
    q.add_argument('--state-version', type=int, required=True)
    a = p.parse_args()
    if a.operation=='stage-dependencies':
        result=stage_dependencies(a.release,a.cache_root);print(json.dumps(result));return 0
    if a.operation=='build-frozen':
        result=build_frozen_release(a.release,timeout_s=a.timeout) if a.run else build_plan(a.release)
        print(json.dumps({k:v for k,v in result.items() if k not in ('plan','source_files')},ensure_ascii=False))
        return 0 if not a.run or result['source_to_build_binding_verified'] else 1
    if a.operation=='inspect-frozen-build':
        result=inspect_built_release(a.release);print(json.dumps(result));return 0 if result['verified'] else 1
    if a.operation=='attest-install':
        source=json.loads(a.source_manifest.read_text())
        result=attest_install(a.install,source_release_id=source['release_id'],expected_packages=a.packages)
        save_manifest(a.output,result)
        print(json.dumps(dict(manifest=str(a.output),files=len(result['installed_files']),
                              installed_tree_digest=result['installed_tree_digest'],motion_authorized=False)))
        return 0
    if a.operation=='inspect-install':
        result=verify_install(json.loads(a.manifest.read_text()))
        print(json.dumps(result));return 0 if result['verified'] else 1
    if a.operation == 'prepare':
        listing = collect(ROOT)
        if listing['file_read_errors']: raise RuntimeError('source inventory errors; packaging refused')
        result = package_source(ROOT, a.output.expanduser(), listing['files'])
        print(json.dumps({'release_id': result['release_id'], 'source_snapshot': str(a.output),
                          'motion_enabled': False, 'installed_artifacts_verified': False}))
        return 0
    if a.operation == 'rollback-plan':
        current = json.loads(a.current.read_text()); target = json.loads(a.target.read_text())
        print(json.dumps(rollback_plan(current, target, a.state_version,
                                       unresolved_tasks=None, stopped_verified=None)))
        return 0
    directory = a.release.expanduser().resolve()
    manifest = json.loads((directory/'manifest.json').read_text())
    result = verify_tree(directory/'source', manifest['source_files'])
    if a.operation == 'activate':
        # Source snapshot is not a runnable/install-attested deployment. Never
        # modify current pointer or start services based only on these hashes.
        print(json.dumps({'activated': False, 'reason': 'INSTALLED_RELEASE_AND_STOP_HANDOFF_REQUIRED',
                          'source_verified': result['verified'], 'motion_authorized': False}))
        return 2
    print(json.dumps({'release_id': manifest['release_id'], **result, 'motion_enabled': False}))
    return 0 if result['verified'] else 1


if __name__ == '__main__': raise SystemExit(main())
