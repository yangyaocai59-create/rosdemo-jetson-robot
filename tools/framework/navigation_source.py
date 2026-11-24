"""Cooperative source-session boundary for an isolated existing Nav2 chain.

Raw producer activity and guarded output must both be new and fresh. This
prevents a downstream smoother/scan guard re-publication from refreshing an old
raw input. It does not prove task identity from bare Twist; trusted start/stop
and NavigationGoalLedger quiescence remain mandatory at session handoff.
"""
from framework.authority_protocol import AuthorityError, identifier, integer, number


class NavigationSourceSession:
    def __init__(self, *, session_id, raw_endpoint, guarded_endpoint, clock,
                 source_max_age_s=.2):
        self.session = identifier(session_id)
        self.raw_endpoint = identifier(raw_endpoint)
        self.guarded_endpoint = identifier(guarded_endpoint)
        self.clock = clock
        self.age = number(source_max_age_s, 'source max age', minimum=.001, maximum=.25)
        self.raw_at = None
        self.raw_seq = -1
        self.output_seq = -1
        self.valid = True
        self.last_now = None

    def _now(self):
        try:
            now = number(self.clock(), 'source monotonic')
        except (ValueError, TypeError):
            self.valid = False
            raise AuthorityError('SOURCE_CLOCK_INVALID')
        if self.last_now is not None and now < self.last_now:
            self.valid = False
        self.last_now = now
        if not self.valid: raise AuthorityError('SOURCE_SESSION_INVALID')
        return now

    def raw_received(self, endpoint, sequence, *, generated_monotonic_s):
        now = self._now()
        try:
            integer(sequence, 'raw sequence'); number(generated_monotonic_s, 'source timestamp')
        except (ValueError, TypeError):
            self.valid = False
            raise AuthorityError('RAW_SOURCE_INVALID')
        if endpoint != self.raw_endpoint or sequence <= self.raw_seq or not 0 <= now-generated_monotonic_s <= self.age:
            self.valid = False
            raise AuthorityError('RAW_SOURCE_INVALID')
        self.raw_seq, self.raw_at = sequence, generated_monotonic_s

    def guarded_received(self, endpoint, sequence, *, linear, angular):
        now = self._now()
        try:
            integer(sequence, 'guarded sequence')
            number(linear, 'linear', minimum=-.15, maximum=.15)
            number(angular, 'angular', minimum=-.4, maximum=.4)
        except (ValueError, TypeError):
            self.valid = False
            raise AuthorityError('GUARDED_SOURCE_INVALID')
        if (endpoint != self.guarded_endpoint or sequence <= self.output_seq or self.raw_at is None
            or not 0 <= now-self.raw_at <= self.age):
            self.valid = False
            raise AuthorityError('GUARDED_SOURCE_INVALID')
        self.output_seq = sequence
        return dict(sequence=sequence, source_session=self.session,
                    generated_monotonic_s=self.raw_at, linear=linear, angular=angular)

    def retire(self):
        self.valid = False
