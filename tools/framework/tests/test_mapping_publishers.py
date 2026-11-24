"""Native mapper's two TF endpoints are a set, never arbitrary selection."""
import copy
from pathlib import Path
import sys
from types import SimpleNamespace as N
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.mapping_publishers import endpoint_ids, read_mapping_session
from framework.localization_session import LocalizationSessionError, read_publisher_session


def endpoint(byte, kind='tf2_msgs/msg/TFMessage', **changes):
    return N(**dict(dict(node_name='slam_toolbox', node_namespace='/', topic_type=kind,
                        endpoint_gid=[byte] * 24), **changes))


def graph():
    return {'/map': [endpoint(1, 'nav_msgs/msg/OccupancyGrid')],
            '/tf': [endpoint(3), endpoint(2), endpoint(4, node_name='ekf')]}


def test_native_two_endpoints_sorted_and_legacy_contract_is_not_silently_changed():
    rows = graph(); observed = read_mapping_session(rows.__getitem__)
    assert observed == dict(node='/slam_toolbox', map_gid='01' * 24, tf_gids=['02' * 24, '03' * 24])
    rows['/tf'].reverse()
    assert read_mapping_session(rows.__getitem__) == observed
    assert endpoint_ids(observed) == frozenset(('01' * 24, '02' * 24, '03' * 24))
    with pytest.raises(LocalizationSessionError): read_publisher_session(rows.__getitem__)


@pytest.mark.parametrize('bad', ['empty', 'three', 'duplicate', 'map_duplicate', 'wrong_namespace', 'wrong_type', 'zero'])
def test_missing_ambiguous_or_invalid_endpoints_fail_closed(bad):
    rows = graph()
    if bad == 'empty': rows['/tf'] = []
    elif bad == 'three': rows['/tf'].append(endpoint(5))
    elif bad == 'duplicate': rows['/tf'][1] = rows['/tf'][0]
    elif bad == 'map_duplicate': rows['/map'] *= 2
    elif bad == 'wrong_namespace': rows['/tf'][0].node_namespace = '/other'
    elif bad == 'wrong_type': rows['/tf'][0].topic_type = 'other'
    else: rows['/tf'][0].endpoint_gid = [0] * 24
    with pytest.raises(LocalizationSessionError): read_mapping_session(rows.__getitem__)


def test_change_during_collection_cannot_bind_mixed_generation():
    rows = graph(); calls = []
    def publishers(topic):
        calls.append(topic)
        if len(calls) == 4: rows['/tf'][0] = endpoint(9)
        return rows[topic]
    with pytest.raises(LocalizationSessionError, match='changed'): read_mapping_session(publishers)


@pytest.mark.parametrize('ids', [[], ['02' * 24] * 2, ['03' * 24, '02' * 24],
                               ['02' * 24, '03' * 24, '04' * 24], '02' * 24, [True], ['01' * 24]])
def test_serialized_tf_set_must_be_canonical_and_disjoint(ids):
    with pytest.raises(ValueError): endpoint_ids(dict(node='/slam_toolbox', map_gid='01' * 24, tf_gids=ids))


def test_legacy_one_gid_record_remains_readable():
    assert endpoint_ids(dict(node='/slam_toolbox', map_gid='01' * 24, tf_gid='02' * 24)) == {'01' * 24, '02' * 24}
