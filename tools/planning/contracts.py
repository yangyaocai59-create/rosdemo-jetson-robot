"""Strict data contract for candidate plans; never grants motion permission."""
import hashlib
import json
import math
from framework.policy import POLICY

_ACTIONS = frozenset(('map_room', 'find_object', 'return_home', 'status', 'cancel'))
_CLARIFICATIONS = {'ambiguous': '请明确要执行的单项任务。',
                   'target_missing': '请明确要寻找的物体。',
                   'recovery_unavailable': '当前没有可用的返航恢复记录。'}
_UNSUPPORTED = {'not_supported': '暂不支持这项任务。'}


def _text(value, name, *, optional=False):
    if optional and value is None:
        return value
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError('invalid '+name)
    return value


def context(value):
    """Validate trusted service/map/capability identities; never trust provider context."""
    keys = {'service_generation', 'map_revision', 'capability_revision', 'recovery_available', 'recovery_revision', 'supported_targets'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('invalid context fields')
    for name in ('service_generation', 'capability_revision'):
        _text(value[name], name)
    _text(value['map_revision'], 'map_revision', optional=True)
    if type(value['recovery_available']) is not bool:
        raise ValueError('invalid recovery_available')
    _text(value['recovery_revision'], 'recovery_revision', optional=True)
    if value['recovery_available'] != (value['recovery_revision'] is not None):
        raise ValueError('recovery identity is required exactly when available')
    targets = value['supported_targets']
    policy_targets = POLICY['search']['supported_targets']
    if (not isinstance(targets, list) or any(not isinstance(target, str) or target not in policy_targets for target in targets)
            or len(set(targets)) != len(targets)):
        raise ValueError('invalid or disabled target list')
    return dict(value, supported_targets=sorted(targets))


def candidate(value, trusted_context):
    """Accept only one known high-level task; extra fields are a hard failure."""
    trusted_context = context(trusted_context)
    if not isinstance(value, dict) or not isinstance(value.get('kind'), str):
        raise ValueError('invalid proposal')
    kind = value['kind']
    if kind in ('clarify', 'unsupported'):
        if set(value) != {'kind', 'code'}:
            raise ValueError('invalid explanation fields')
        code = value['code']
        allowed = _CLARIFICATIONS if kind == 'clarify' else _UNSUPPORTED
        if not isinstance(code, str) or code not in allowed:
            raise ValueError('unknown explanation code')
        return {'kind': kind, 'code': code, 'message': allowed[code]}
    if kind != 'plan' or value.get('action') not in _ACTIONS:
        raise ValueError('unsupported proposal kind or action')
    action = value['action']
    expected = {'kind', 'action', 'target'} if action == 'find_object' else {'kind', 'action'}
    if set(value) != expected:
        raise ValueError('extra or missing plan fields')
    if action == 'find_object':
        if not isinstance(value['target'], str) or value['target'] not in trusted_context['supported_targets']:
            raise ValueError('unsupported target')
        if trusted_context['map_revision'] is None:
            return {'kind':'clarify', 'code':'ambiguous', 'message':_CLARIFICATIONS['ambiguous']}
    if action == 'return_home' and not trusted_context['recovery_available']:
        return {'kind':'clarify', 'code':'recovery_unavailable', 'message':_CLARIFICATIONS['recovery_unavailable']}
    return dict(value)


def digest(plan, trusted_context, expires_monotonic_s):
    # Bind the expiry as well as every trusted context identity and the plan.
    if type(expires_monotonic_s) not in (int, float) or not math.isfinite(expires_monotonic_s):
        raise ValueError('invalid expiry')
    value = {'plan': plan, 'context': context(trusted_context), 'expires_monotonic_s':expires_monotonic_s}
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def confirmation_check(proposal, current_context, confirmed_digest, *, now):
    """Check stale/mutated proposals only; the result never authorizes motion."""
    result = {'valid':False, 'motion_authorized':False}
    try:
        if not isinstance(proposal, dict) or set(proposal) != {'schema_version','plan','context','plan_digest','expires_monotonic_s','motion_authorized'}:
            return dict(result, reason='invalid_proposal')
        if type(proposal['schema_version']) is not int or proposal['schema_version'] != 1 or proposal['motion_authorized'] is not False:
            return dict(result, reason='invalid_proposal')
        expiry = proposal['expires_monotonic_s']
        if type(now) not in (int,float) or type(expiry) not in (int,float) or not math.isfinite(now) or not math.isfinite(expiry) or now >= expiry:
            return dict(result, reason='expired')
        current = context(current_context)
        if current != context(proposal['context']): return dict(result, reason='context_changed')
        plan = candidate(proposal['plan'], current)
        if plan.get('kind') != 'plan' or plan != proposal['plan']:
            return dict(result, reason='invalid_proposal')
        actual = digest(plan, current, expiry)
        if not isinstance(confirmed_digest, str) or confirmed_digest != actual or proposal['plan_digest'] != actual:
            return dict(result, reason='confirmation_mismatch')
        return {'valid':True, 'reason':'match', 'motion_authorized':False}
    except (TypeError, ValueError, KeyError, OverflowError):
        return dict(result, reason='invalid_proposal')
