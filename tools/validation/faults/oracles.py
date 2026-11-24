"""Independent assertions for output traces; process exit isn't a stop fact."""
import math


def no_nonzero_after(trace, boundary):
    if type(boundary) not in (int, float) or not math.isfinite(boundary):
        raise ValueError('invalid output boundary')
    if not isinstance(trace, list) or not trace: return False
    previous = None
    for item in trace:
        if not isinstance(item, dict) or set(item) != {'at', 'linear', 'angular'}: return False
        for value in item.values():
            if type(value) not in (int, float) or not math.isfinite(value): return False
        if previous is not None and item['at'] < previous: return False
        previous = item['at']
        if item['at'] >= boundary and (item['linear'] != 0 or item['angular'] != 0): return False
    return previous >= boundary
