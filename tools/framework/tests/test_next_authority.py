"""No ROS/device access: lease deadlines, replay and local socket boundaries."""
import sys
from pathlib import Path
import socket
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError, decode, encode
from framework.authority_ipc import AuthorityClient, AuthorityServer
from framework.motion_authority import MotionAuthority, FinalLeaseGate


class Clock:
    def __init__(self): self.now = 10.
    def __call__(self): return self.now


def prepared():
    clock = Clock()
    a = MotionAuthority('robot', 'boot', clock=clock)
    a.reconcile_boot(no_unresolved_owners=True, output_isolated=True, stopped_verified=True)
    ctx = dict(robot_id='robot', boot_id='boot', service_generation='manager',
               localization_epoch='epoch', release_id='release', policy_digest='policy')
    receipt = a.reserve('task', ctx, readiness_verified=True, source_session='producer')
    a.health(receipt, 0, ready=True, context_digest=receipt['context_digest'])
    a.activate(receipt, launch_receipt='launch', producer_quiescent=True)
    a.submit(receipt, 0, source_session='producer', generated_monotonic_s=clock(), linear=.15, angular=.4)
    return clock, a, receipt, ctx


def gate(a, clock):
    return FinalLeaseGate(authority_generation=a.generation, boot_id=a.boot_id, clock=clock)


def test_boot_and_reservation_never_grant_speed():
    clock = Clock(); a = MotionAuthority('robot', 'boot', clock=clock)
    assert a.snapshot()['state'] == 'BOOT_LOCKED'
    with pytest.raises(AuthorityError):
        a.reconcile_boot(no_unresolved_owners=True, output_isolated=True, stopped_verified=None)
    assert a.snapshot()['stopped_verified'] is None


def test_end_to_end_deadline_cannot_be_revived_by_queued_renewal():
    clock, a, receipt, _ = prepared()
    g = gate(a, clock); g.receive(a.snapshot())
    assert g.tick() == (.15, .4)
    clock.now += .51
    with pytest.raises(AuthorityError):
        a.renew(receipt, 1, service_generation='manager')
    assert a.snapshot()['state'] == 'DRAINING'
    assert g.tick() == (0., 0.)
    with pytest.raises(AuthorityError):
        g.receive(a.snapshot())


def test_stale_command_is_not_made_fresh_by_new_snapshot():
    clock, a, receipt, _ = prepared()
    clock.now += .21
    assert a.snapshot()['reason_code'] == 'COMMAND_STALE'
    g = gate(a, clock); g.receive(a.snapshot())
    assert g.tick() == (0., 0.)


@pytest.mark.parametrize('field,value', [('fence', 2), ('task_id', 'other'),
    ('source_session', 'other'), ('authority_generation', 'old'), ('boot_id', 'old')])
def test_other_lease_cannot_revoke_or_renew_current_identity(field, value):
    clock, a, receipt, _ = prepared()
    forged = dict(receipt, **{field: value})
    with pytest.raises(AuthorityError): a.renew(forged, 1, service_generation='manager')
    assert a.snapshot()['state'] == 'ACTIVE'


def test_exact_task_revocation_is_sticky_and_not_stop_proof():
    clock, a, receipt, _ = prepared()
    with pytest.raises(AuthorityError): a.revoke('other')
    ack = a.revoke('task')
    assert ack['revoke_acknowledged'] and ack['stopped_verified'] is None
    assert a.snapshot()['state'] == 'DRAINING'
    with pytest.raises(AuthorityError): a.renew(receipt, 1, service_generation='manager')
    assert a.revoke('task') == ack


def test_context_invalidation_blocks_cached_nonzero():
    clock, a, receipt, _ = prepared()
    a.invalidate_context(receipt['context_digest'])
    g = gate(a, clock); g.receive(a.snapshot())
    assert g.tick() == (0., 0.)


@pytest.mark.parametrize('delta', [-1, .31])
def test_clock_regression_and_stale_health_are_conservative(delta):
    clock, a, receipt, _ = prepared()
    clock.now += delta
    with pytest.raises(AuthorityError): a.renew(receipt, 1, service_generation='manager')
    assert a.state in ('FAULT_LOCKED', 'DRAINING')


@pytest.mark.parametrize('kwargs', [dict(sequence=0), dict(source_session='old'),
    dict(generated_monotonic_s=8.), dict(generated_monotonic_s=11.)])
def test_command_replay_wrong_producer_or_age_drains(kwargs):
    clock, a, receipt, _ = prepared()
    fields = dict(sequence=1, source_session='producer', generated_monotonic_s=clock(), linear=.1, angular=0.)
    fields.update(kwargs)
    with pytest.raises(AuthorityError): a.submit(receipt, **fields)
    assert a.snapshot()['state'] == 'DRAINING'


def test_handoff_missing_stop_evidence_keeps_owner():
    clock, a, receipt, _ = prepared()
    a.revoke('task')
    result = a.finish_handoff(receipt, evidence={'task_id': 'task', 'handoff_requested_monotonic_s': clock()})
    assert not result['can_release'] and a.owner is not None


def test_bounded_private_socket_has_single_writer_and_no_boot_bypass(tmp_path):
    clock, a, receipt, _ = prepared()
    root = tmp_path/'private'
    with AuthorityServer(root, a) as server:
        client = AuthorityClient(server.path)
        assert client.call('snapshot')['state'] == 'ACTIVE'
        with pytest.raises((BlockingIOError, OSError)):
            AuthorityServer(root, a).start()
        with pytest.raises(AuthorityError):
            client.call('reconcile_boot', no_unresolved_owners=True)
        assert client.call('revoke', task_id='task', reason='OPERATOR_CANCEL')['stopped_verified'] is None
        assert client.call('snapshot')['state'] == 'DRAINING'
    assert not server.path.exists()


def test_producer_receipt_cannot_refresh_health_or_renew_manager_authority(tmp_path):
    clock,authority,receipt,_=prepared()
    with AuthorityServer(tmp_path/'private',authority) as server:
        source=AuthorityClient(server.path)
        issuer=AuthorityClient(server.path,manager_capability=server.manager_capability)
        for client in (source,AuthorityClient(server.path,manager_capability='0'*64)):
            with pytest.raises(AuthorityError,match='MANAGER_CAPABILITY_REQUIRED'):
                client.call('renew',receipt=receipt,sequence=1,service_generation='manager')
        # Bypass client-side rejection to exercise the actual server boundary.
        with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as channel:
            channel.settimeout(.5);channel.connect(str(server.path))
            channel.sendall(encode(dict(schema_version=1,operation='health',arguments=dict(
                receipt=receipt,sequence=1,ready=True,context_digest=receipt['context_digest']))))
            assert decode(channel.recv(16384))=={'ok':False,'code':'MANAGER_CAPABILITY_REQUIRED'}
        assert authority.snapshot()['state']=='ACTIVE'
        issuer.call('health',receipt=receipt,sequence=1,ready=True,context_digest=receipt['context_digest'])
        issuer.call('renew',receipt=receipt,sequence=1,service_generation='manager')
        snapshot=source.call('snapshot')
        assert server.manager_capability not in str(snapshot) and server.manager_capability not in str(receipt)
        clock.now+=.51
        with pytest.raises(AuthorityError):issuer.call('renew',receipt=receipt,sequence=2,service_generation='manager')
        assert source.call('snapshot')['state']=='DRAINING'


def test_slow_connection_does_not_block_cancel(tmp_path):
    _, a, _, _ = prepared()
    with AuthorityServer(tmp_path/'private', a) as server:
        slow = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            slow.connect(str(server.path))
            client = AuthorityClient(server.path)
            assert client.call('revoke', task_id='task', reason='OPERATOR_CANCEL')['revoke_acknowledged']
        finally: slow.close()


@pytest.mark.parametrize('raw', [b'{"a":1,"a":2}', b'{"x":NaN}', b'[]'*9000])
def test_json_duplicate_keys_nonfinite_and_oversize_rejected(raw):
    with pytest.raises(ValueError): decode(raw)


def test_same_robot_cannot_bypass_authority_using_different_directories(tmp_path):
    _, a, _, _ = prepared()
    b = MotionAuthority(a.robot_id, a.boot_id)
    with AuthorityServer(tmp_path/'first', a):
        with pytest.raises(OSError): AuthorityServer(tmp_path/'second', b).start()


@pytest.mark.parametrize('field,value', [('linear', float('nan')), ('linear', .151),
                                         ('angular', .401), ('sequence', True)])
def test_malformed_current_command_drains_instead_of_retaining_last_speed(field, value):
    clock, a, receipt, _ = prepared()
    fields = dict(sequence=1, source_session='producer', generated_monotonic_s=clock(), linear=.1, angular=0.)
    fields[field] = value
    with pytest.raises(AuthorityError): a.submit(receipt, **fields)
    assert a.snapshot()['state'] == 'DRAINING'


@pytest.mark.parametrize('mutate', [lambda v: v.update(schema_version=True),
    lambda v: v['command'].update(linear=1.), lambda v: v['command'].update(angular=float('nan')),
    lambda v: v.update(deadline=float('inf'))])
def test_malformed_snapshot_invalidates_guard(mutate):
    clock, a, _, _ = prepared(); g = gate(a, clock)
    v = a.snapshot(); mutate(v)
    with pytest.raises(AuthorityError): g.receive(v)
    assert g.tick() == (0., 0.)


def test_late_health_cannot_revive_an_already_stale_active_lease():
    clock,a,receipt,_=prepared()
    clock.now += .31
    with pytest.raises(AuthorityError):
        a.health(receipt,1,ready=True,context_digest=receipt['context_digest'])
    assert a.snapshot()['state']=='DRAINING'


def test_complete_stop_handoff_allows_new_fence_but_not_old_receipt():
    clock,a,receipt,ctx=prepared();a.revoke('task')
    requested=clock();clock.now += .8
    evidence=dict(task_id='task',handoff_requested_monotonic_s=requested,
        new_goals_disabled=True,heartbeat_disabled=True,
        goal=dict(pending_acceptance=False,issued=True,id='old-goal',terminal_status=5,
                  issued_monotonic_s=requested-.1,terminal_received_monotonic_s=requested+.1),
        supervisor=dict(pause_acknowledged=True,enabled=False,received_monotonic_s=clock()),
        wheels=[dict(received_monotonic_s=requested+.1*i,velocity=[0,0,0,0]) for i in range(2,9)],
        executor_exited=True,process_group_gone=True,legacy_locks_free=True)
    assert a.finish_handoff(receipt,evidence=evidence)['can_release']
    new=a.reserve('next-task',ctx,readiness_verified=True,source_session='new-producer')
    assert new['fence']>receipt['fence']
    with pytest.raises(AuthorityError): a.renew(receipt,1,service_generation='manager')
