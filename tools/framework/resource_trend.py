"""Bounded, request-driven resource history; no background thread or disk writes."""
import math
import threading
import time
from collections import deque


def _finite_number(value):
    """Keep malformed telemetry out of the UI without inventing readings."""
    if type(value) not in (int, float):
        return None
    try:
        return value if math.isfinite(value) else None
    except (OverflowError, ValueError):
        return None


class ResourceTrend:
    def __init__(self, capacity=120, interval_s=30):
        self.rows = deque(maxlen=capacity)
        self.interval_s = interval_s
        self.last = None
        self.lock = threading.Lock()

    def observe(self, sample, monotonic_s=None):
        now = time.monotonic() if monotonic_s is None else monotonic_s
        if _finite_number(now) is None:
            raise ValueError('invalid monotonic time')
        sample = sample if isinstance(sample, dict) else {}
        temperature = sample.get('temperature_c')
        temperature = temperature if isinstance(temperature, dict) else {}
        with self.lock:
            if self.last is None or now-self.last >= self.interval_s:
                row = {key: _finite_number(sample.get(key)) for key in ('checked_unix_s','memory_available_mib','disk_free_gib')}
                temps = [value for raw in temperature.values()
                         if (value := _finite_number(raw)) is not None]
                row['max_temperature_c'] = max(temps) if temps else None
                self.rows.append(row);self.last=now
            rows = [dict(row) for row in self.rows]
        return {'samples': rows, 'capacity': self.rows.maxlen,
                'minimum_interval_s': self.interval_s,
                'scope': 'this_service_instance_on_demand',
                'continuous_monitoring': False,
                'note': '仅在页面查询时采样，最多保留120条；重启清空，不补造停采期间的数据，不参与自动返航。'}
