from copy import deepcopy
from types import SimpleNamespace as Obj

import pytest

from rosdemo_lidar.evidence import compare_scans, scan_digest


def scan():
    return Obj(header=Obj(stamp=Obj(sec=10, nanosec=123), frame_id='laser'),
               angle_min=-1.0, angle_max=1.0, angle_increment=1.0,
               time_increment=0.05, scan_time=0.1, range_min=0.05, range_max=16.0,
               ranges=[1.0, float('inf'), 2.0], intensities=[1.0, 0.0, 2.0])


def test_identical_fields_and_no_return_have_identical_digest():
    original = scan()
    assert scan_digest(original) == scan_digest(deepcopy(original))


@pytest.mark.parametrize('field', [
    'angle_min', 'angle_max', 'angle_increment', 'time_increment', 'scan_time',
    'range_min', 'range_max', 'ranges', 'intensities'])
def test_each_payload_field_change_is_detected(field):
    original, changed = scan(), scan()
    if field in ('ranges', 'intensities'):
        getattr(changed, field)[0] += 0.01
    else:
        setattr(changed, field, getattr(changed, field) + 0.01)
    assert scan_digest(original) != scan_digest(changed)


@pytest.mark.parametrize('field', ['sec', 'nanosec', 'frame_id'])
def test_header_changes_are_detected(field):
    original, changed = scan(), scan()
    if field == 'frame_id':
        changed.header.frame_id = 'other'
    else:
        setattr(changed.header.stamp, field, getattr(changed.header.stamp, field) + 1)
    assert scan_digest(original) != scan_digest(changed)


def test_missing_evidence_and_real_mismatches_are_distinct():
    assert compare_scans({1: 'a'}, {1: 'a', 2: 'b'}, min_pairs=1) == dict(
        method='all_LaserScan_fields_by_source_stamp_not_CDR_bytes',
        paired=1, matched=1, forwarded=2, raw=1, missing_raw_stamps=[2],
        mismatched_stamps=[], minimum_pairs=1, passed=True)
    assert not compare_scans({1: 'a'}, {1: 'b'}, min_pairs=1)['passed']
    assert not compare_scans({1: 'a'}, {1: 'a'}, min_pairs=30)['passed']
