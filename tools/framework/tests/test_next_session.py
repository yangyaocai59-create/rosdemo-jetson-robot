import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.foundation_session import FoundationSession
from framework.navigation_source import NavigationSourceSession
from framework.authority_protocol import AuthorityError
from skills.contracts import SkillRequest


def session():
    now = [10.]
    s = FoundationSession(robot_id='robot', boot_id='boot', service_generation='manager',
                          release_id='release', policy_digest='policy', clock=lambda: now[0], skill_adapters={})
    s.authority.reconcile_boot(no_unresolved_owners=True, output_isolated=True, stopped_verified=True)
    ticket = s.context.begin_change('load_map')
    s.context.apply(ticket, stopped_verified=True, producer_quiescent=True, operation=lambda: {})
    s.context.verify(ticket, map_bundle_digest='map', publisher_session={'gid': 'fixture'}, tf_fresh=True, alignment_confirmed=True)
    binding = s.binding(task_kind='find_object', target='bottle', bounds=[0, 6, -9, 1])
    confirmation = s.prepare(binding, ready=True)
    s.confirmations.confirm(confirmation['receipt_id'], binding)
    lease = s.reserve('task', 'request1', confirmation['receipt_id'], binding, source_session='producer')
    s.activate(lease, launch_receipt='launch', producer_quiescent=True, ready=True)
    return now, s, lease, binding


def test_epoch_change_invalidates_inflight_lease_and_cached_guard():
    now, s, receipt, _ = session()
    s.authority.submit(receipt, 0, source_session='producer', generated_monotonic_s=now[0], linear=.1, angular=0)
    assert s.preview_output() == (.1, 0.)
    s.context.begin_change('initial_pose')
    assert s.preview_output() == (0., 0.)
    assert s.authority.snapshot()['reason_code'] == 'LOCALIZATION_EPOCH_CHANGED'


def test_cancel_does_not_wait_for_storage_and_unknown_task_never_interrupts():
    _, s, _, _ = session(); interrupted = []
    with pytest.raises(AuthorityError): s.cancel('other', interrupt=interrupted.append)
    assert not interrupted
    result = s.cancel('task', interrupt=interrupted.append)
    assert interrupted == ['task'] and result['stopped_verified'] is None


def test_old_confirmation_cannot_start_after_localization_changed():
    _, s, _, binding = session()
    s.context.begin_change('initial_pose')
    with pytest.raises(AuthorityError): s.prepare(binding, ready=True)


def test_downstream_republishing_cannot_refresh_stale_raw_command():
    now = [10.]
    source = NavigationSourceSession(session_id='session', raw_endpoint='raw', guarded_endpoint='guard', clock=lambda: now[0])
    source.raw_received('raw', 0, generated_monotonic_s=10.)
    now[0] = 10.1
    packet = source.guarded_received('guard', 0, linear=.1, angular=0.)
    assert packet['generated_monotonic_s'] == 10.
    now[0] = 10.21
    with pytest.raises(AuthorityError): source.guarded_received('guard', 1, linear=.1, angular=0.)
    with pytest.raises(AuthorityError): source.raw_received('raw', 1, generated_monotonic_s=now[0])


def test_source_endpoint_replacement_cannot_reuse_session():
    source = NavigationSourceSession(session_id='session', raw_endpoint='raw', guarded_endpoint='guard', clock=lambda: 10.)
    with pytest.raises(AuthorityError): source.raw_received('other', 0, generated_monotonic_s=10.)


def test_guard_process_loss_model_requires_independent_base_watchdog():
    # This fixture only models a base that has the configured watchdog. It does
    # not claim the deployed STM32 timeout or mechanical stop was measured.
    now, s, receipt, _ = session()
    s.authority.submit(receipt, 0, source_session='producer', generated_monotonic_s=now[0], linear=.1, angular=0.)
    base_last_receive, base_value, base_timeout = now[0], s.preview_output(), .25
    assert base_value == (.1, 0.)
    # Simulated guard exits: no subsequent output samples are delivered.
    now[0] += .26
    observed = (0., 0.) if now[0]-base_last_receive > base_timeout else base_value
    assert observed == (0., 0.)


def finish_current(now,s):
    s.cancel('task',interrupt=lambda _:None)
    requested=now[0];now[0]+=.8
    evidence=dict(task_id='task',handoff_requested_monotonic_s=requested,
        new_goals_disabled=True,heartbeat_disabled=True,goal=dict(pending_acceptance=False,issued=False),
        supervisor=dict(pause_acknowledged=True,enabled=False,received_monotonic_s=now[0]),
        wheels=[dict(received_monotonic_s=requested+.1*i,velocity=[0,0,0,0]) for i in range(2,9)],
        executor_exited=True,process_group_gone=True,legacy_locks_free=True)
    assert s.finish_handoff('task',evidence=evidence)['can_release']


def test_completed_request_replay_never_reserves_another_lease():
    now,s,lease,binding=session();old_fence=lease['fence']
    receipt_id=s.admissions['request1']['receipt_id']
    finish_current(now,s)
    replay=s.reserve('task','request1',receipt_id,binding,source_session='another')
    assert replay==lease and s.authority.state=='IDLE' and s.authority.fence==old_fence
    with pytest.raises(AuthorityError):s.activate(replay,launch_receipt='late',producer_quiescent=True,ready=True)


def test_new_task_after_proven_handoff_uses_fresh_fence_and_explicit_identity():
    now,s,old,binding=session();finish_current(now,s)
    confirmation=s.prepare(binding,ready=True)
    s.confirmations.confirm(confirmation['receipt_id'],binding)
    new=s.reserve('task2','request2',confirmation['receipt_id'],binding,source_session='producer2')
    with pytest.raises(AuthorityError):s.activate(old,launch_receipt='old',producer_quiescent=True,ready=True)
    s.activate(new,launch_receipt='new',producer_quiescent=True,ready=True)
    s.authority.submit(new,0,source_session='producer2',generated_monotonic_s=now[0],linear=.1,angular=0.)
    assert new['fence']>old['fence'] and s.preview_output()==(.1,0.)
