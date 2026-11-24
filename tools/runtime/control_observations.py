"""Fresh independent runtime observations for the lease Manager.

Read-only, memory bounded and transport independent. These observations never
reserve/activate/renew a lease. Endpoint checks are cooperative graph evidence,
not DDS authentication. Native source stamps are retained: reading a snapshot
does not make an old sensor sample new. No missing field defaults to healthy.
"""
import copy
from collections import deque
import re
import threading
import time
from framework.authority_protocol import AuthorityError, context, digest, identifier, integer, number


STREAM_LIMITS = {'scan': .35, 'odom': .5, 'wheels': .5, 'tf': 1., 'safety': 1.6, 'output': .1}


def endpoint(value):
    if not isinstance(value, str) or re.fullmatch('[0-9a-f]{48}', value) is None or value == '0' * 48:
        raise ValueError('nonzero 24-byte endpoint identity required')
    return value


class RuntimeControlObservations:
    def __init__(self, expected_context, *, authority_generation, clock=time.monotonic,
                 wall_clock=time.time, graph_max_age_s=.15):
        self.expected = context(expected_context)
        self.context_digest = digest(self.expected)
        self.generation = identifier(authority_generation)
        self.clock, self.wall_clock = clock, wall_clock
        self.graph_limit = number(graph_max_age_s, 'graph TTL', minimum=.01, maximum=.2)
        self.lock = threading.RLock()
        self.born = self.last_now = number(clock(), 'observer start')
        self.offset = number(wall_clock(), 'observer wall') - self.born
        self.endpoints = None
        self.graph_time = None
        self.values = {}
        self.wheels = deque(maxlen=100)
        self.sequence = 0
        self.error = None
        self.publication = None
        self.last_publication = None

    def _now(self):
        now = number(self.clock(), 'observation time')
        if now < self.last_now or abs(number(self.wall_clock(), 'observation wall') - now - self.offset) > .05:
            self.error = self.error or 'CONTROL_OBSERVATION_CLOCK_CHANGED'
        self.last_now = max(now, self.last_now)
        if self.error: raise AuthorityError(self.error)
        return now

    def invalidate(self, reason='CONTROL_OBSERVATION_INVALID'):
        with self.lock: self.error = self.error or identifier(reason)

    def graph(self, identities):
        """Trusted adapter supplies current sole endpoints, including final output.

        TF is checked through its controlled localization session and tf2
        chain, rather than pretending /tf has only one publisher.
        """
        with self.lock:
            now = self._now()
            try:
                if not isinstance(identities, dict) or set(identities) != {'scan', 'odom', 'wheels', 'safety', 'output', 'cmd_vel'}:
                    raise ValueError('exact observation graph required')
                identities = {key: endpoint(value) for key, value in identities.items()}
                if len(set(identities.values())) != len(identities):
                    raise ValueError('distinct publisher endpoints required')
                if self.endpoints is not None and identities != self.endpoints:
                    raise AuthorityError('CONTROL_OBSERVATION_ENDPOINT_CHANGED')
                self.endpoints = identities
                self.graph_time = now
            except Exception as exc:
                self.error = getattr(exc, 'code', 'CONTROL_OBSERVATION_GRAPH_INVALID')
                raise

    def observe(self, kind, value, *, generated_monotonic_s=None, source_timestamp_ns=None):
        with self.lock:
            now = self._now()
            try:
                if kind not in STREAM_LIMITS: raise ValueError('unknown control observation')
                if (generated_monotonic_s is None) == (source_timestamp_ns is None):
                    raise ValueError('one native source clock required')
                marker = ('ros', source_timestamp_ns) if source_timestamp_ns is not None else ('monotonic', generated_monotonic_s)
                if source_timestamp_ns is not None:
                    integer(source_timestamp_ns, 'source timestamp', minimum=1)
                    generated = source_timestamp_ns / 1e9 - self.offset
                    # Epoch seconds lose sub-microsecond precision in a float.
                    # Clamp only conversion roundoff, never a real future stamp.
                    if now < generated <= now + 1e-6: generated = now
                else:
                    generated = number(generated_monotonic_s, 'native observation time')
                if not self.born <= generated <= now or now - generated > STREAM_LIMITS[kind]:
                    raise AuthorityError('CONTROL_OBSERVATION_SOURCE_STALE')
                previous = self.values.get(kind)
                if previous is not None and marker[0] != previous['marker'][0]:
                    raise AuthorityError('CONTROL_OBSERVATION_CLOCK_KIND_CHANGED')
                if previous is not None and marker[1] <= previous['marker'][1]:
                    if marker == previous['marker'] and value == previous['value']: return False
                    raise AuthorityError('CONTROL_OBSERVATION_SOURCE_REGRESSED')
                if previous is not None and generated <= previous['generated']:
                    # tf2 may return the same latest transform across timer
                    # checks. A repeated source is ignored, never refreshed.
                    if generated == previous['generated'] and value == previous['value']: return False
                    raise AuthorityError('CONTROL_OBSERVATION_SOURCE_REGRESSED')
                checked = self._value(kind, value)
                row = dict(generated=generated, received=now, value=checked, marker=marker)
                self.values[kind] = row
                if kind == 'wheels': self.wheels.append(row)
                return True
            except Exception as exc:
                self.error = getattr(exc, 'code', 'CONTROL_OBSERVATION_PAYLOAD_INVALID')
                raise

    def _value(self, kind, value):
        if kind == 'wheels':
            if not isinstance(value, (tuple, list)) or len(value) != 4:
                raise ValueError('four wheel velocities required')
            return [number(v, 'wheel velocity', minimum=-1000, maximum=1000) for v in value]
        if not isinstance(value, dict): raise ValueError('structured observation required')
        if kind in ('scan', 'odom'):
            if set(value) != {'valid'} or value['valid'] is not True:
                raise ValueError('validated sensor observation required')
        elif kind == 'tf':
            if (set(value) != {'valid','localization_epoch'} or value['valid'] is not True
                    or value['localization_epoch'] != self.expected['localization_epoch']):
                raise AuthorityError('CONTROL_OBSERVATION_CONTEXT_CHANGED')
        elif kind == 'safety':
            if (set(value) != {'ready', 'enabled', 'motion_output', 'external_navigation', 'session'}
                    or value['ready'] is not True or type(value['enabled']) is not bool
                    or value['motion_output'] is not True or value['external_navigation'] is not True):
                raise ValueError('explicit healthy supervisor state required')
            identifier(value['session'])
            previous = self.values.get(kind)
            if previous and value['session'] != previous['value']['session']:
                raise AuthorityError('CONTROL_OBSERVATION_SUPERVISOR_REPLACED')
        elif kind == 'output':
            if (set(value) != {'ready', 'authority_generation', 'boot_id', 'publisher_endpoint'}
                    or value['ready'] is not True or value['authority_generation'] != self.generation
                    or value['boot_id'] != self.expected['boot_id']):
                raise ValueError('bound final output observation required')
            endpoint(value['publisher_endpoint'])
        return copy.deepcopy(value)

    def _fresh(self, kind, now):
        row = self.values.get(kind)
        if row is None or not 0 <= now-row['generated'] <= STREAM_LIMITS[kind]:
            raise AuthorityError('CONTROL_' + kind.upper() + '_STALE')
        return row

    def _graph(self, now):
        if self.graph_time is None or not 0 <= now-self.graph_time <= self.graph_limit:
            raise AuthorityError('CONTROL_GRAPH_STALE')

    def inputs(self, binding):
        with self.lock:
            now = self._now(); self._graph(now)
            if (not isinstance(binding, dict) or binding.get('context_digest') != self.context_digest
                    or type(binding.get('schema_version')) is not int or binding['schema_version'] != 1
                    or binding.get('authority_generation') != self.generation
                    or binding.get('boot_id') != self.expected['boot_id']):
                raise AuthorityError('CONTROL_OBSERVATION_CONTEXT_CHANGED')
            for key in ('task_id', 'source_session'): identifier(binding.get(key))
            integer(binding.get('fence'), 'owner fence', minimum=1)
            for kind in STREAM_LIMITS: self._fresh(kind, now)
            output = self.values['output']['value']
            if output['publisher_endpoint'] != self.endpoints['cmd_vel']:
                raise AuthorityError('CONTROL_FINAL_PUBLISHER_CHANGED')
            self.sequence += 1
            # This timestamp is the new independent evaluation, not a sensor
            # timestamp. Each source's actual age was checked separately above.
            return dict(schema_version=1, task_id=binding['task_id'], context_digest=self.context_digest,
                source_session=binding['source_session'], input_seq=self.sequence,
                generated_monotonic_s=now, ready=True)

    def output(self):
        with self.lock:
            now = self._now(); self._graph(now)
            row = self._fresh('output', now)
            if row['value']['publisher_endpoint'] != self.endpoints['cmd_vel']:
                raise AuthorityError('CONTROL_FINAL_PUBLISHER_CHANGED')
            return dict(row['value'], received_monotonic_s=row['generated'])

    def observe_publication(self,value):
        """Optional output extension; old status cannot establish zero output."""
        with self.lock:
            now=self._now()
            if value is None:
                self.publication=None
                return
            try:
                if (not isinstance(value,dict) or set(value)!={'schema_version','sequence','generated_monotonic_s','velocity'}
                        or type(value['schema_version']) is not int or value['schema_version']!=1):
                    raise ValueError('typed output publication required')
                sequence=integer(value['sequence'],'publication sequence',minimum=1)
                stamp=number(value['generated_monotonic_s'],'publication source time')
                velocity=value['velocity']
                if not isinstance(velocity,list) or len(velocity)!=6:raise ValueError('six output components required')
                for v in velocity:number(v,'output velocity',minimum=-1000,maximum=1000)
                if stamp<self.born:return  # Queued pre-observer receipt is not usable.
                if stamp>now:raise AuthorityError('CONTROL_PUBLICATION_FUTURE')
                previous=self.last_publication
                if previous and (sequence<=previous['sequence'] or stamp<=previous['generated_monotonic_s']):
                    if value==previous:return
                    raise AuthorityError('CONTROL_PUBLICATION_REPLAY')
                self.publication=copy.deepcopy(value)
                self.last_publication=copy.deepcopy(value)
            except Exception as exc:
                self.error=getattr(exc,'code','CONTROL_PUBLICATION_INVALID');raise

    def output_publication(self):
        with self.lock:
            output=self.output();now=self._now();row=self.publication
            if row is None or not 0<=now-row['generated_monotonic_s']<=STREAM_LIMITS['output']:
                raise AuthorityError('CONTROL_PUBLICATION_STALE')
            return dict(output,publication=copy.deepcopy(row))

    def wheel_stop(self, since):
        """Independent evidence only, never inferred from a stop request."""
        with self.lock:
            now = self._now(); number(since, 'stop request time')
            self._fresh('wheels', now)
            samples = [row for row in self.wheels if row['generated'] >= since]
            stopped = (len(samples) >= 4 and samples[-1]['generated']-samples[0]['generated'] >= .5
                and all(abs(v) <= 1e-6 for row in samples for v in row['value'])
                and all(b['generated']-a['generated'] <= .2 for a, b in zip(samples, samples[1:])))
            return dict(stopped_verified=stopped, samples=[dict(received_monotonic_s=row['generated'],
                velocity=list(row['value'])) for row in samples])

    def snapshot(self):
        with self.lock:
            now = number(self.clock(), 'diagnostic observation time')
            return dict(schema_version=1, reason_code=self.error, source_ages_s={
                k: now-v['generated'] for k, v in self.values.items()},
                graph_age_s=None if self.graph_time is None else now-self.graph_time,
                input_sequence=self.sequence, endpoint_binding=self.endpoints is not None,
                stopped_verified=None, scope='cooperating_graph_and_native_timestamps',
                authority_granted=False)
