#!/usr/bin/env python3
"""Run a fixed targeted L0/L1 fault matrix. No arbitrary commands or robot IO."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
CASES = {
 'F01': ('tools/tasks/tests/test_operator_launch_permit.py', 'test_prepared_record_failure_does_not_release_permit'),
 'F02': ('tools/tasks/tests/test_operator_launch_permit.py', 'test_cancellation_while_popen_adapter_blocks_prevents_launcher_exec'),
 'F03': ('tools/framework/tests/test_next_authority.py', 'test_end_to_end_deadline_cannot_be_revived_by_queued_renewal'),
 'F04': ('tools/framework/tests/test_next_authority.py', 'test_clock_regression_and_stale_health_are_conservative'),
 'F05': ('tools/framework/tests/test_next_session.py', 'test_guard_process_loss_model_requires_independent_base_watchdog'),
 'F06': ('tools/framework/tests/test_next_authority.py', 'test_command_replay_wrong_producer_or_age_drains'),
 'F07': ('tools/skills/tests/test_navigation_transport.py', 'test_cleanup_resolves_late_acceptance_and_waits_for_terminal'),
 'F08': ('tools/skills/tests/test_navigation_transport.py', 'test_cancel_acknowledgement_is_not_a_terminal_or_stop'),
 'F09': ('tools/skills/tests/test_navigation_transport.py', 'test_late_old_results_cannot_mutate_new_goal'),
 'F10': ('tools/tasks/tests/test_active_cancel_delivery.py', 'test_signal_reaches_registered_process_before_manager_lock_is_available'),
 'F11': ('tools/tasks/tests/test_terminal_persistence_failure.py', 'test_manager_save_failure_after_event_preserves_uncertainty'),
 'F12': ('tools/tasks/tests/test_terminal_persistence_failure.py', 'test_event_append_failure_preserves_marker_and_owner_across_restart'),
 'F13': ('tools/framework/tests/test_next_context_receipts.py', 'test_relocalization_same_gid_still_new_epoch'),
 'F14': ('tools/framework/tests/test_next_session.py', 'test_old_confirmation_cannot_start_after_localization_changed'),
 'F15': ('tools/framework/tests/test_next_context_receipts.py', 'test_receipt_changed_target_and_epoch_rejected'),
 'F16': ('tools/camera/tests/test_two_frame_confirmation.py', 'test_duplicates_and_late_frames_cannot_complete'),
 'F17': ('tools/camera/tests/test_two_frame_confirmation.py', 'test_two_distinct_fresh_frames_confirm_only_once_and_snapshot'),
 'F18': ('tools/skills/tests/test_next_runner.py', 'test_timeout_keeps_single_worker_quarantined_until_cleanup'),
 'F19': ('tools/skills/tests/test_next_runner.py', 'test_duplicate_same_call_never_runs_twice'),
 'F20': ('tools/framework/tests/test_next_authority.py', 'test_same_robot_cannot_bypass_authority_using_different_directories'),
 'F21': ('tools/voice/tests/test_next_interaction.py', 'test_timeout_does_not_release_audio_until_child_cleanup'),
 'F22': ('tools/planning/tests/test_process_provider.py', 'test_prompt_injection_never_becomes_command'),
 'F23': ('tools/framework/tests/test_next_release.py', 'test_old_or_duplicate_loaded_component_blocked'),
 'F24': ('tools/framework/tests/test_next_context_receipts.py', 'test_receipt_needs_confirmation_and_capacity_is_bounded'),
}


def source_hashes():
    names = set(path for path, _ in CASES.values())
    for directory in ('tools/framework', 'tools/skills', 'tools/planning', 'tools/voice'):
        names.update(str(p.relative_to(ROOT)) for p in (ROOT/directory).rglob('*.py'))
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sorted(names)}


def run(output):
    output = Path(output).absolute()
    output.mkdir(parents=True, exist_ok=False)
    before = source_hashes()
    junit, log = output/'matrix.xml', output/'matrix.log'
    args = [sys.executable, '-m', 'pytest', '-q', '--import-mode=importlib', '--junitxml='+str(junit)]
    args += sorted(set(path+'::'+name for path, name in CASES.values()))
    try:
        with log.open('wb') as stream:
            result = subprocess.run(args, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=90, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        code = result.returncode
    except subprocess.TimeoutExpired:
        code = None
    rows = {}
    testcases = list(ET.parse(junit).iter('testcase')) if junit.is_file() else []
    for case_id, (path, name) in CASES.items():
        selected = [t for t in testcases if t.get('name', '').split('[')[0] == name]
        passed = bool(selected) and all(not any(t.find(tag) is not None for tag in ('failure', 'error', 'skipped')) for t in selected)
        rows[case_id] = dict(verified=passed, tests=len(selected), test_path=path, test_name=name,
                             coverage='targeted_software_invariant_only', hardware_verified=False)
    after = source_hashes()
    report = dict(schema_version=1, created_unix_s=time.time(), cases=rows,
                  all_targeted_cases_passed=code == 0 and all(r['verified'] for r in rows.values()) and before == after,
                  source_before=before, source_after=after, source_unchanged=before == after,
                  motion_submitted=False, hardware_verified=False, ros_nodes_started=False,
                  limitation='No physical stop, native localization bypass or real deployment acceptance is claimed.')
    (output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', action='store_true'); p.add_argument('--output', type=Path)
    a = p.parse_args()
    if not a.run:
        print('Fixed 24-case software fault matrix; use --run --output NEW_DIRECTORY. No robot motion.')
        return 0
    if a.output is None: p.error('--output required')
    report = run(a.output)
    print(a.output/'report.json')
    return 0 if report['all_targeted_cases_passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
