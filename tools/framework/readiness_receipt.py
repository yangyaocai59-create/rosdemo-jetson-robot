"""Server-owned, single-use, generation-bound readiness receipts; memory only."""
import copy
import secrets
import threading
import time
from framework.authority_protocol import AuthorityError, digest, identifier, json_copy, number


class ReadinessReceipts:
    def __init__(self, service_generation, *, clock=time.monotonic, ttl_s=30., capacity=1024):
        self.generation = identifier(service_generation)
        self.clock = clock
        self.ttl = number(ttl_s, 'receipt ttl', minimum=.01, maximum=300)
        if type(capacity) is not int or not 1 <= capacity <= 10000:
            raise ValueError('invalid receipt capacity')
        self.capacity = capacity
        self.lock = threading.RLock()
        self.rows = {}
        self.requests = {}
        self.last_now = None

    def _now(self):
        now = number(self.clock(), 'monotonic')
        if self.last_now is not None and now < self.last_now:
            self.rows.clear()
            self.last_now = now
            raise AuthorityError('READINESS_CLOCK_REGRESSED')
        self.last_now = now
        return now

    def issue(self, binding, *, ready):
        frozen = json_copy(binding)
        if ready is not True or not isinstance(frozen, dict) or not frozen:
            raise AuthorityError('FRESH_READINESS_REQUIRED')
        with self.lock:
            now = self._now()
            # Consumed request receipts are not silently evicted and replayed.
            self.rows = {k: v for k, v in self.rows.items() if v['expires'] > now or v['request_id'] is not None}
            # A clock regression invalidates confirmations but deliberately
            # retains historical request results. Count those tombstones too;
            # clearing rows must not allow an unbounded requests dictionary.
            retained=len(self.requests)+sum(row['request_id'] is None for row in self.rows.values())
            if retained >= self.capacity:
                raise AuthorityError('READINESS_CAPACITY_REACHED')
            receipt = secrets.token_hex(24)
            self.rows[receipt] = dict(binding=frozen, digest=digest(frozen), issued=now,
                                      expires=now+self.ttl, request_id=None, confirmed=False)
            return dict(receipt_id=receipt, service_generation=self.generation,
                        expires_monotonic_s=now+self.ttl, motion_authorized=False)

    def confirm(self, receipt_id, binding):
        with self.lock:
            now = self._now(); row = self._row(receipt_id, binding, now)
            if row['request_id'] is not None:
                raise AuthorityError('READINESS_ALREADY_CONSUMED')
            row['confirmed'] = True

    def _row(self, receipt_id, binding, now):
        if not isinstance(receipt_id, str) or receipt_id not in self.rows:
            raise AuthorityError('READINESS_RECEIPT_UNKNOWN')
        row = self.rows[receipt_id]
        if now >= row['expires'] or row['digest'] != digest(binding):
            raise AuthorityError('READINESS_RECEIPT_EXPIRED_OR_CHANGED')
        return row

    def consume(self, request_id, receipt_id, binding):
        identifier(request_id)
        with self.lock:
            now = self._now()
            # Query the existing receipt BEFORE checking one-use/expiry.
            if request_id in self.requests:
                existing = self.requests[request_id]
                if existing['receipt_id'] != receipt_id or existing['binding_digest'] != digest(binding):
                    raise AuthorityError('REQUEST_PAYLOAD_CONFLICT')
                return copy.deepcopy(existing)
            row = self._row(receipt_id, binding, now)
            if row['confirmed'] is not True or row['request_id'] is not None:
                raise AuthorityError('CONFIRMATION_REQUIRED_OR_USED')
            row['request_id'] = request_id
            receipt = dict(request_id=request_id, receipt_id=receipt_id,
                           binding_digest=row['digest'], state='PREPARED', motion_authorized=False)
            self.requests[request_id] = receipt
            return copy.deepcopy(receipt)
