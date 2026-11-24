"""Pure analysis of a bounded, read-only observation window."""
import math


def assess(rows, start, end):
    issues = []
    stats = {}
    limits = {'scan': .35, 'odom': .5, 'state': 1.6, 'tf': .5}
    for name, limit in limits.items():
        samples = [(t, valid) for t, valid in rows.get(name, []) if start <= t <= end]
        gaps = [b[0]-a[0] for a, b in zip(samples, samples[1:])]
        max_gap = max(gaps, default=None)
        stats[name] = {'count': len(samples), 'max_gap_s': max_gap,
                       'invalid_count': sum(not valid for _, valid in samples),
                       'first_delay_s': samples[0][0]-start if samples else None,
                       'last_age_s': end-samples[-1][0] if samples else None}
        if (len(samples) < 2 or max_gap is None or max_gap > limit or
                start+limit < samples[0][0] or end-samples[-1][0] > limit or
                not all(valid for _, valid in samples)):
            issues.append({'scan':'雷达连续性或时间戳异常', 'odom':'里程计连续性或时间戳异常',
                           'state':'监督器未持续保持暂停和就绪', 'tf':'定位TF未持续更新或已过期'}[name])
    return issues, stats


def valid_header(msg, ros_now_ns, max_age):
    stamp = msg.header.stamp.sec*1000000000 + msg.header.stamp.nanosec
    age = (ros_now_ns-stamp)/1e9
    return stamp > 0 and math.isfinite(age) and -.5 <= age <= max_age
