"""Short-lived same-view hint; never exposes target pose or detection box."""
from search_policy import object_candidate


class CandidateContinuity:
    def __init__(self, target, horizon_ns=2_000_000_000):
        self.target = target
        self.horizon_ns = horizon_ns
        self.last_stamp_ns = None
        self.recheck_used = False

    def observe(self, message, now_ns):
        if object_candidate(message, now_ns, self.target) is not None:
            stamp = message['stamp_ns']
            if self.last_stamp_ns is None or stamp > self.last_stamp_ns:
                self.last_stamp_ns = stamp

    def should_recheck(self, now_ns, fresh_present):
        """One stationary extra look only. Expired, future and reused hints fail."""
        if (self.recheck_used or fresh_present or self.last_stamp_ns is None or
                not 0 <= now_ns-self.last_stamp_ns <= self.horizon_ns):
            return False
        self.recheck_used = True
        return True
