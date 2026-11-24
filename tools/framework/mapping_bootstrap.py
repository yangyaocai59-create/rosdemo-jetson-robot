"""Trusted zero-only mapping preparation evidence, not motion permission.

A live SLAM session has no saved four-file map bundle yet. Keep that identity
separate; never substitute a session ID into a disk-map digest field. Runtime
collectors supply native source times and observations, not HTTP clients.
"""
import re
from framework.authority_protocol import AuthorityError,exact,identifier,json_copy,number
from framework.mapping_publishers import endpoint_ids


def _schema(value):
    if type(value['schema_version']) is not int or value['schema_version']!=1:
        raise ValueError('unsupported mapping bootstrap evidence schema')


def zero_evidence(value,ticket,boot_id,now):
    value=json_copy(exact(value,('schema_version','change_id','boot_id','authority_generation',
        'generated_monotonic_s','final_output_zero','nonzero_authorized',
        'stopped_verified','producer_quiescent')))
    _schema(value);identifier(value['authority_generation'])
    stamp=number(value['generated_monotonic_s'],'zero observation time')
    if (value['change_id']!=ticket['change_id'] or value['boot_id']!=boot_id
            or not 0<=now-stamp<=.2 or value['final_output_zero'] is not True
            or value['nonzero_authorized'] is not False or value['stopped_verified'] is not True
            or value['producer_quiescent'] is not True):
        raise AuthorityError('MAPPING_ZERO_PREPARATION_UNVERIFIED')
    return value


def startup_receipt(value,ticket,boot_id,started,now):
    value=json_copy(exact(value,('schema_version','change_id','boot_id','session_id',
        'started_monotonic_s','zero_only')))
    _schema(value);identifier(value['session_id'])
    stamp=number(value['started_monotonic_s'],'mapping session start')
    if (value['change_id']!=ticket['change_id'] or value['boot_id']!=boot_id
            or value['zero_only'] is not True or not started<=stamp<=now):
        raise AuthorityError('MAPPING_STARTUP_RECEIPT_INVALID')
    return value


def mapping_observation(value,startup,ticket,boot_id,authority_generation,now):
    value=json_copy(exact(value,('schema_version','change_id','boot_id','session_id',
        'publisher_session','map_frame','base_frame','map_revision',
        'map_generated_monotonic_s','tf_generated_monotonic_s',
        'generated_monotonic_s','departure_pose','zero')))
    _schema(value)
    if (value['change_id']!=ticket['change_id'] or value['boot_id']!=boot_id
            or value['session_id']!=startup['session_id']
            or value['map_frame']!='map' or value['base_frame']!='base_footprint'):
        raise AuthorityError('MAPPING_OBSERVATION_IDENTITY_CHANGED')
    for key,ttl in (('generated_monotonic_s',.2),('map_generated_monotonic_s',2.),
                    ('tf_generated_monotonic_s',1.)):
        stamp=number(value[key],key)
        if not startup['started_monotonic_s']<=stamp<=now or now-stamp>ttl:
            raise AuthorityError('MAPPING_OBSERVATION_STALE')
    endpoint_ids(value['publisher_session'])
    if not isinstance(value['map_revision'],str) or re.fullmatch('[0-9a-f]{64}',value['map_revision']) is None:
        raise ValueError('map observation revision digest required')
    pose=value['departure_pose']
    if not isinstance(pose,list) or len(pose)!=3:raise ValueError('measured planar departure pose required')
    for coordinate in pose:number(coordinate,'departure coordinate',minimum=-100000,maximum=100000)
    zero=zero_evidence(value['zero'],ticket,boot_id,now)
    if zero['authority_generation']!=authority_generation:
        raise AuthorityError('MAPPING_ZERO_AUTHORITY_CHANGED')
    return value


def cleanup_receipt(value,ticket,boot_id):
    """Private Runtime evidence; never accept cleanup claims from a client."""
    value=json_copy(exact(value,('schema_version','boot_id','ticket','session_id','state','cleanup')))
    _schema(value);identifier(value['session_id'])
    recorded=exact(value['ticket'],('change_id','epoch_seq','operation'))
    identifier(recorded['change_id'])
    if type(recorded['epoch_seq']) is not int or recorded['epoch_seq']<1 or recorded['operation']!='initialize_mapping':
        raise ValueError('exact owned mapping cleanup ticket required')
    if value['ticket']!=ticket or value['boot_id']!=boot_id or value['state']!='CLOSED':
        raise AuthorityError('MAPPING_CLEANUP_IDENTITY_MISMATCH')
    cleanup=value['cleanup']
    if (not isinstance(cleanup,dict) or type(cleanup.get('created')) is not bool
            or cleanup.get('cleanup_verified') is not True
            or cleanup['created'] and (cleanup.get('leader_exited') is not True
                                      or cleanup.get('process_group_gone') is not True)):
        raise AuthorityError('MAPPING_CLEANUP_UNVERIFIED')
    return value
