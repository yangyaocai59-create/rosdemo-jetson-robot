"""Shared progress envelope. Progress never certifies stop or final success."""
import math
import time
from framework.schema_v1 import PHASES


def progress(state, message, source, task_id=None, now=None):
    return {'schema_version': 1, 'state': state, 'message': message,
            'updated_unix_s': time.time() if now is None else now,
            'producer': source, 'task_id': task_id,
            'evidence_kind': 'progress_only', 'stop_verified': False}


def inspect_status(value, task_id, now=None, last_accepted_stamp=None):
    now = time.time() if now is None else now
    result = {'valid': False, 'reason': 'missing_or_invalid',
              'age_s': None, 'identity': 'unavailable',
              'progress_is_stop_proof': False}
    if not isinstance(value, dict):
        return result
    if 'schema_version' in value and (type(value['schema_version']) is not int or value['schema_version'] != 1):
        result['reason'] = 'unsupported_schema'
        return result
    if 'evidence_kind' in value and value['evidence_kind'] != 'progress_only':
        result['reason'] = 'invalid_evidence_kind'
        return result
    owner = value.get('task_id')
    result['identity'] = 'legacy_unbound' if owner is None else 'matched' if owner == task_id else 'mismatch'
    if result['identity'] == 'mismatch':
        result['reason'] = 'task_identity_mismatch'
        return result
    stamp = value.get('updated_unix_s')
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
        result['reason'] = 'invalid_timestamp'
        return result
    age = now - stamp
    result['age_s'] = round(age, 3)
    if not -2 <= age <= 15:
        result['reason'] = 'stale' if age > 15 else 'future_timestamp'
        return result
    if last_accepted_stamp is not None and stamp < last_accepted_stamp:
        result['reason'] = 'out_of_order'
        return result
    if not isinstance(value.get('state'), str) or value['state'] not in PHASES or not isinstance(value.get('message'), str) or len(value['message']) > 2000:
        result['reason'] = 'invalid_fields'
        return result
    result.update(valid=True, reason='fresh_progress')
    return result
