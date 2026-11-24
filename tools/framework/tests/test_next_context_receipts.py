import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from framework.localization_epoch import LocalizationContextAuthority
from framework.readiness_receipt import ReadinessReceipts


def ready_context(revoke=lambda _: None, mode='localization'):
    c = LocalizationContextAuthority('boot', revoke=revoke)
    ticket = c.begin_change('load_map')
    c.apply(ticket, stopped_verified=True, producer_quiescent=True, operation=lambda: {'loaded': True})
    value = c.verify(ticket, map_bundle_digest='maphash', publisher_session={'gid': 'same'},
                     tf_fresh=True, alignment_confirmed=True, mode=mode)
    return c, value


def test_old_context_invalid_before_revoke_callback_returns():
    calls = []
    c, old = ready_context()
    def revoke(previous):
        calls.append(previous['context_id'])
        with pytest.raises(AuthorityError): c.require(old['context_id'])
    c.revoke = revoke
    c.begin_change('initial_pose')
    assert calls == [old['context_id']]


def test_relocalization_same_gid_still_new_epoch():
    c, old = ready_context()
    ticket = c.begin_change('initial_pose')
    c.apply(ticket, stopped_verified=True, producer_quiescent=True, operation=lambda: {})
    value = c.verify(ticket, map_bundle_digest='maphash', publisher_session={'gid': 'same'},
                     tf_fresh=True, alignment_confirmed=True)
    assert value['context_id'] != old['context_id'] and value['epoch_seq'] > old['epoch_seq']
    with pytest.raises(AuthorityError): c.require(old['context_id'])
    assert value['load_ack_verified'] is False


def test_no_apply_before_stop_and_no_auto_ready_on_error():
    c = LocalizationContextAuthority('boot', revoke=lambda _: None)
    ticket = c.begin_change('load_map'); effects = []
    with pytest.raises(AuthorityError):
        c.apply(ticket, stopped_verified=None, producer_quiescent=True, operation=lambda: effects.append(1))
    assert not effects
    with pytest.raises(RuntimeError):
        c.apply(ticket, stopped_verified=True, producer_quiescent=True,
                operation=lambda: (_ for _ in ()).throw(RuntimeError('load error')))
    assert c.current()['state'] == 'FAULT'
    with pytest.raises(AuthorityError): c.verify(ticket, map_bundle_digest='hash', publisher_session={'gid': 'same'}, tf_fresh=True, alignment_confirmed=True)


def test_mapping_revisions_do_not_create_epochs():
    c, old = ready_context(mode='mapping')
    c.observe_map_revision('revision2')
    assert c.require(old['context_id'])['epoch_seq'] == old['epoch_seq']


def test_revocation_failure_never_applies_pose():
    c, old = ready_context()
    c.revoke = lambda _: (_ for _ in ()).throw(RuntimeError('authority unavailable'))
    with pytest.raises(RuntimeError): c.begin_change('reset')
    assert c.current()['state'] == 'FAULT'


def test_late_revoke_success_cannot_overwrite_a_concurrent_context_fault():
    c, _ = ready_context()
    def revoke(previous):c.fail(dict(c.pending),'PUBLISHER_REPLACEMENT_UNRESOLVED')
    c.revoke=revoke
    with pytest.raises(AuthorityError,match='LOCALIZATION_REVOCATION_SUPERSEDED'):
        c.begin_change('reset')
    assert c.current()['state']=='FAULT'
    assert c.current()['reason_code']=='PUBLISHER_REPLACEMENT_UNRESOLVED'


def test_context_mutation_cannot_modify_authority():
    c, value = ready_context(); value['context_id'] = 'forged'
    assert c.current()['context']['context_id'] != 'forged'


def test_receipt_changed_target_and_epoch_rejected():
    now = [10.]; r = ReadinessReceipts('service', clock=lambda: now[0])
    binding = {'target': 'bottle', 'epoch': 'e1'}
    rec = r.issue(binding, ready=True)
    for changed in ({'target': 'apple', 'epoch': 'e1'}, {'target': 'bottle', 'epoch': 'e2'}):
        with pytest.raises(AuthorityError): r.confirm(rec['receipt_id'], changed)
    r.confirm(rec['receipt_id'], binding)
    result = r.consume('request1', rec['receipt_id'], binding)
    now[0] += 40
    assert r.consume('request1', rec['receipt_id'], binding) == result
    with pytest.raises(AuthorityError): r.consume('request2', rec['receipt_id'], binding)


def test_receipt_needs_confirmation_and_capacity_is_bounded():
    r = ReadinessReceipts('service', capacity=1)
    rec = r.issue({'epoch': 'e1'}, ready=True)
    with pytest.raises(AuthorityError): r.consume('request1', rec['receipt_id'], {'epoch': 'e1'})
    with pytest.raises(AuthorityError): r.issue({'epoch': 'e1'}, ready=True)
    other = ReadinessReceipts('newservice')
    with pytest.raises(AuthorityError): other.confirm(rec['receipt_id'], {'epoch': 'e1'})


def test_backwards_clock_invalidates_confirmations():
    now = [10.]; r = ReadinessReceipts('service', clock=lambda: now[0])
    rec = r.issue({'epoch': 'e1'}, ready=True)
    now[0] = 9.
    with pytest.raises(AuthorityError): r.confirm(rec['receipt_id'], {'epoch': 'e1'})
    now[0] = 10.
    with pytest.raises(AuthorityError): r.confirm(rec['receipt_id'], {'epoch': 'e1'})


def test_clock_reset_does_not_bypass_capacity_of_consumed_request_receipts():
    now=[10.];r=ReadinessReceipts('service',clock=lambda:now[0],capacity=1)
    binding={'epoch':'e1'}
    receipt=r.issue(binding,ready=True)
    r.confirm(receipt['receipt_id'],binding)
    original=r.consume('request1',receipt['receipt_id'],binding)
    now[0]=9.
    with pytest.raises(AuthorityError,match='READINESS_CLOCK_REGRESSED'):
        r.issue(binding,ready=True)
    # Historical idempotency remains queryable, never a fresh motion grant.
    assert r.consume('request1',receipt['receipt_id'],binding)==original
    with pytest.raises(AuthorityError,match='READINESS_CAPACITY_REACHED'):
        r.issue(binding,ready=True)
