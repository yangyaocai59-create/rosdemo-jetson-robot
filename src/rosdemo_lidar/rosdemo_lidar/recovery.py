"""ROS-independent recovery policy. All deadlines use a monotonic clock."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Limits:
    startup_timeout: float = 8.0
    scan_timeout: float = 1.0
    retry_delay: float = 2.0
    max_source_age: float = 0.5
    future_tolerance: float = 0.1

    def __post_init__(self):
        for name, value in vars(self).items():
            if not math.isfinite(value) or value <= 0:
                raise ValueError(name + ' must be finite and positive')
        if self.startup_timeout < self.scan_timeout:
            raise ValueError('startup_timeout must be >= scan_timeout')


class Recovery:
    def __init__(self, limits=Limits()):
        self.limits = limits
        self.state = 'WAIT_DEVICE'
        self.reason = 'waiting for device'
        self.started = None
        self.last_receive = None
        self.last_stamp_ns = None
        self.source_floor_ns = None
        self.retry_at = 0.0
        self.generation = 0
        self.accepted = 0
        self.rejected = 0

    def tick(self, now, present, alive):
        if self.state in ('CLOSED', 'STOPPING'):
            return None
        if self.state in ('WAIT_DEVICE', 'BACKOFF'):
            if not present:
                self.state = 'WAIT_DEVICE'
                self.reason = 'device absent or inaccessible'
            elif now >= self.retry_at:
                return 'start'
            return None
        reason = None
        if not alive:
            reason = 'driver exited'
        elif not present:
            reason = 'device absent or inaccessible'
        elif self.state == 'STARTING' and now - self.started >= self.limits.startup_timeout:
            reason = 'startup scan timeout'
        elif self.state == 'RUNNING' and now - self.last_receive >= self.limits.scan_timeout:
            reason = 'fresh scan timeout'
        if reason is not None:
            self.state = 'STOPPING'
            self.reason = reason
            self.last_receive = None
            return 'stop'
        return None

    def did_start(self, now, source_floor_ns):
        self.state = 'STARTING'
        self.reason = 'waiting for new scan'
        self.started = now
        self.source_floor_ns = source_floor_ns
        self.last_receive = None
        self.last_stamp_ns = None
        self.generation += 1

    def did_stop(self, now):
        self.state = 'BACKOFF'
        self.retry_at = now + self.limits.retry_delay
        self.last_receive = None
        self.last_stamp_ns = None
        self.source_floor_ns = None

    def receive(self, stamp_ns, ros_now_ns, now, valid=True):
        age = (ros_now_ns - stamp_ns) / 1e9
        good = (
            self.state in ('STARTING', 'RUNNING') and valid
            and stamp_ns > 0 and stamp_ns >= self.source_floor_ns
            and -self.limits.future_tolerance <= age <= self.limits.max_source_age
            and (self.last_stamp_ns is None or stamp_ns > self.last_stamp_ns)
        )
        if not good:
            self.rejected += 1
            return False
        self.last_receive = now
        self.last_stamp_ns = stamp_ns
        self.accepted += 1
        self.state = 'RUNNING'
        self.reason = 'fresh scan received'
        return True

    def healthy(self, now, ros_now_ns):
        if self.state != 'RUNNING' or self.last_receive is None:
            return False
        age = (ros_now_ns - self.last_stamp_ns) / 1e9
        return (now - self.last_receive < self.limits.scan_timeout
                and -self.limits.future_tolerance <= age <= self.limits.max_source_age)


def valid_scan(msg, frame_id):
    """Validate C1 scan shape. Positive infinity is a legitimate no-return."""
    n = len(msg.ranges)
    fields = (msg.angle_min, msg.angle_max, msg.angle_increment,
              msg.range_min, msg.range_max, msg.scan_time, msg.time_increment)
    if (msg.header.frame_id != frame_id or n < 2
            or len(msg.intensities) not in (0, n)
            or not all(math.isfinite(x) for x in fields)
            or msg.angle_increment <= 0 or msg.angle_max <= msg.angle_min
            or msg.range_min < 0 or msg.range_max <= msg.range_min
            or msg.scan_time <= 0 or msg.time_increment < 0
            or msg.header.stamp.sec < 0
            or not 0 <= msg.header.stamp.nanosec < 1_000_000_000):
        return False
    if not math.isclose(msg.angle_max - msg.angle_min,
                        (n - 1) * msg.angle_increment, rel_tol=1e-4, abs_tol=1e-5):
        return False
    return (all((math.isfinite(x) and x >= 0) or x == math.inf for x in msg.ranges)
            and all(math.isfinite(x) and x >= 0 for x in msg.intensities))
