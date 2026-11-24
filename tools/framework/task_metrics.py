"""Bounded historical receipt statistics, never a safety or planning input."""
from collections import Counter
from framework.result_contract import normalize, validate_terminal


def summarize(records):
    seen = set()
    outcomes = Counter()
    types = Counter()
    facts = {name: {'true': 0, 'false': 0, 'unknown': 0}
             for name in ('returned', 'stopped_verified')}
    completed = 0
    active = 0
    invalid = 0
    interrupted = 0
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']:
            invalid += 1
            continue
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        if row.get('state') not in ('finished', 'interrupted'):
            active += 1
            continue
        completed += 1
        interrupted += int(row['state'] == 'interrupted')
        kind = row.get('task')
        types[kind if isinstance(kind, str) else 'unknown'] += 1
        result = row.get('result')
        try:
            validate_terminal(result)
            failure = normalize(result, kind)['failure']['code']
        except (ValueError, TypeError, AttributeError):
            outcomes['INVALID_OR_MISSING_RESULT'] += 1
            for field in facts:
                facts[field]['unknown'] += 1
            continue
        outcomes[failure] += 1
        for field in facts:
            value = result.get(field)
            facts[field]['true' if value is True else 'false' if value is False else 'unknown'] += 1
    return {'schema_version': 1, 'unique_records': len(seen),
            'terminal_records': completed, 'active_excluded': active,
            'interrupted_records': interrupted, 'invalid_records': invalid,
            'by_task_type': dict(types), 'by_outcome': dict(outcomes),
            'facts': facts, 'automatic_decisions': False,
            'scope': 'current_and_latest_20_history_records; not lifetime statistics',
            'note': '分母为本次读取的终态记录；未知不算成功，人工停车确认不替代自动证据。不同场地、版本和任务混合，不能当作系统成功率验收。'}
