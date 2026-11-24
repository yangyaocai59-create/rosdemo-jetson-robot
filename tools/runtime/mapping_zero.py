"""Compose observed zero output and wheels with independent owner evidence.

No context/TF is needed to wait for a new map. This creates no lease and never
turns IDLE alone, an output process heartbeat, or a cancel ACK into stopped.
All suppliers belong to the same trusted runtime; no HTTP payload suppliers.
"""
import time
from framework.authority_protocol import AuthorityError,exact,identifier,number


class MappingZeroCollector:
    def __init__(self,observations,*,authority_snapshot,producer_snapshot,boot_id,
                 authority_generation,clock=time.monotonic):
        if not callable(authority_snapshot) or not callable(producer_snapshot):
            raise ValueError('trusted authority and actual producer owner required')
        self.observations=observations;self.authority_snapshot=authority_snapshot
        self.producer_snapshot=producer_snapshot;self.clock=clock
        self.boot_id=identifier(boot_id);self.generation=identifier(authority_generation)

    def collect(self,ticket,*,since):
        change=identifier(ticket['change_id']);since=number(since,'zero preparation start')
        began=number(self.clock(),'zero collection start')
        if since>began:raise AuthorityError('MAPPING_ZERO_CLOCK_INVALID')
        # A reservation is also forbidden: another owner must not activate
        # while mapping preparation is being evaluated.
        first=self.authority_snapshot()
        output=self.observations.output_publication()
        wheels=self.observations.wheel_stop(since)
        producer=self.producer_snapshot(change)
        # Re-read after a potentially slow owner callback, rather than freezing
        # a pre-callback zero/stop result into a fresh composite receipt.
        output=self.observations.output_publication()
        wheels=self.observations.wheel_stop(since)
        final=self.authority_snapshot()
        checked=number(self.clock(),'zero collection completion')
        if checked<began:raise AuthorityError('MAPPING_ZERO_CLOCK_INVALID')
        for snapshot in (first,final):
            if (not isinstance(snapshot,dict) or type(snapshot.get('schema_version')) is not int
                    or snapshot['schema_version']!=1 or snapshot.get('boot_id')!=self.boot_id
                    or snapshot.get('authority_generation')!=self.generation or snapshot.get('state')!='IDLE'
                    or snapshot.get('context_digest') is not None or snapshot.get('source_session') is not None
                    or snapshot.get('command') is not None):
                raise AuthorityError('MAPPING_ZERO_AUTHORITY_NOT_IDLE')
            stamp=number(snapshot.get('sampled_monotonic_s'),'authority sample')
            if not since<=stamp<=checked or checked-stamp>.1:raise AuthorityError('MAPPING_ZERO_AUTHORITY_STALE')
        if (type(first.get('revision')) is not int or first['revision']<0 or type(final.get('revision')) is not int
                or first['revision']!=final['revision']):raise AuthorityError('MAPPING_ZERO_AUTHORITY_CHANGED')
        if output.get('boot_id')!=self.boot_id or output.get('authority_generation')!=self.generation:
            raise AuthorityError('MAPPING_ZERO_OUTPUT_IDENTITY_CHANGED')
        stamp=number(output['publication']['generated_monotonic_s'],'published command time')
        if (not since<=stamp<=checked or checked-stamp>.1
                or checked-number(output['received_monotonic_s'],'output status source')>.1):
            raise AuthorityError('MAPPING_ZERO_OUTPUT_STALE')
        if any(v!=0 for v in output['publication']['velocity']):raise AuthorityError('MAPPING_OUTPUT_NONZERO')
        # Collector is bound to the independent sensor store, which already
        # checks distinct wheel samples, interval and half-second stop window.
        if wheels.get('stopped_verified') is not True:
            return dict(stopped_verified=False,producer_quiescent=False)
        if not wheels['samples'] or checked-wheels['samples'][-1]['received_monotonic_s']>.5:
            raise AuthorityError('MAPPING_ZERO_WHEELS_STALE')
        exact(producer,('schema_version','change_id','boot_id','authority_generation',
                       'generated_monotonic_s','quiescent'))
        if (type(producer['schema_version']) is not int or producer['schema_version']!=1
                or producer['change_id']!=change or producer['boot_id']!=self.boot_id
                or producer['authority_generation']!=self.generation or producer['quiescent'] is not True):
            raise AuthorityError('MAPPING_PRODUCER_NOT_QUIESCENT')
        stamp=number(producer['generated_monotonic_s'],'producer owner observation')
        if not since<=stamp<=checked or checked-stamp>.2:raise AuthorityError('MAPPING_PRODUCER_STALE')
        return dict(schema_version=1,change_id=change,boot_id=self.boot_id,
            authority_generation=self.generation,generated_monotonic_s=checked,
            final_output_zero=True,nonzero_authorized=False,stopped_verified=True,producer_quiescent=True)
