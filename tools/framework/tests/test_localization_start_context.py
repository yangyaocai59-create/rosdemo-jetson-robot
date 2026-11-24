"""Offline receipt integrity and preflight/executor restart boundary checks."""
import copy
import json
import sys
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.localization_session import (PublisherSession, LocalizationSessionError,
    make_start_context, parse_start_context, verify_start_context)


def probe():
    return {'ready':True,'loaded_map':{'prefix':'/maps/current','mode':'localization','sha256':'a'*64,'disk_bundle':{'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},
        'publisher_session':{'scope':'observed_dds_publisher_endpoints','invalidated':False,
          'error':None,'expected':{'node':'/slam_toolbox','map_gid':'01'*24,'tf_gid':'02'*24}}}}


def test_receipt_roundtrip_is_independent_and_does_not_authorize_motion():
    check=probe();receipt=make_start_context(check,'task-1')
    check['loaded_map']['publisher_session']['expected']['map_gid']='09'*24
    assert receipt['publisher_session']['map_gid']=='01'*24
    assert 'allow_motion' not in receipt
    verify_start_context(json.dumps(receipt),task_id='task-1',prefix='/maps/./current',
                         pgm_sha256='a'*64,map_bundle_digest='2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b',session=PublisherSession('/slam_toolbox','01'*24,'02'*24))


@pytest.mark.parametrize('field,value',[
    ('task_id','other-task'),('prefix','/maps/another'),('pgm_sha256','b'*64),
    ('session',PublisherSession('/slam_toolbox','09'*24,'02'*24)),
    ('session',PublisherSession('/slam_toolbox','01'*24,'09'*24)),
])
def test_changed_context_cannot_reuse_preflight(field,value):
    expected=dict(task_id='task-1',prefix='/maps/current',pgm_sha256='a'*64,map_bundle_digest='2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b',
                  session=PublisherSession('/slam_toolbox','01'*24,'02'*24))
    expected[field]=value
    with pytest.raises(LocalizationSessionError,match='changed since'):
        verify_start_context(make_start_context(probe(),'task-1'),**expected)


@pytest.mark.parametrize('mutate',[
    lambda r:r.update(schema_version=True),lambda r:r.update(task_id=''),
    lambda r:r.update(task_id='x'*257),lambda r:r.update(prefix='relative'),
    lambda r:r.update(prefix='/maps/\x00current'),lambda r:r.update(pgm_sha256='a'*63),
    lambda r:r.update(extra='ignored'),lambda r:r['publisher_session'].update(map_gid='00'*24),
    lambda r:r['publisher_session'].update(tf_gid='A'*48),
    lambda r:r['publisher_session'].update(node='/other/slam_toolbox'),
])
def test_malformed_receipts_fail_closed(mutate):
    receipt=make_start_context(probe(),'task-1');mutate(receipt)
    with pytest.raises(LocalizationSessionError):parse_start_context(receipt)


@pytest.mark.parametrize('mutate',[
    lambda p:p.update(ready=1),lambda p:p.pop('loaded_map'),
    lambda p:p['loaded_map'].update(mode='mapping'),
    lambda p:p['loaded_map']['publisher_session'].update(invalidated=True),
    lambda p:p['loaded_map']['publisher_session'].update(error='discovery failed'),
])
def test_unready_or_invalidated_preflight_cannot_create_context(mutate):
    check=probe();mutate(check)
    with pytest.raises(LocalizationSessionError):make_start_context(check,'task-1')


def test_invalid_json_and_oversized_input_rejected():
    for text in ('{','x'*4097,'[]'):
        with pytest.raises(LocalizationSessionError):parse_start_context(text)
