import math
from types import SimpleNamespace as Obj

import pytest

from rosdemo_lidar.recovery import Limits, Recovery, valid_scan


def scan():
    return Obj(header=Obj(frame_id='laser', stamp=Obj(sec=100, nanosec=0)),
               angle_min=-1.0, angle_max=1.0, angle_increment=1.0,
               range_min=0.05, range_max=16.0, scan_time=0.1, time_increment=0.05,
               ranges=[1.0, math.inf, 2.0], intensities=[1.0, 0.0, 2.0])


def running():
    recovery = Recovery()
    recovery.did_start(0.0, 100_000_000_000)
    assert recovery.receive(100_100_000_000, 100_200_000_000, 1.0)
    return recovery


@pytest.mark.parametrize('field', list(vars(Limits())))
@pytest.mark.parametrize('bad', [0.0, -1.0, math.nan, math.inf])
def test_invalid_limits(field, bad):
    with pytest.raises(ValueError):
        Limits(**{field: bad})


def test_startup_shorter_than_running_timeout():
    with pytest.raises(ValueError):
        Limits(startup_timeout=0.5)


def test_absent_device_waits_without_starting():
    r = Recovery()
    assert r.tick(50, False, False) is None
    assert r.state == 'WAIT_DEVICE'
    assert r.tick(51, True, False) == 'start'


def test_alive_node_without_scans_times_out_at_startup():
    r = Recovery()
    r.did_start(0, 100_000_000_000)
    assert r.tick(7.99, True, True) is None
    assert r.tick(8, True, True) == 'stop'
    assert r.reason == 'startup scan timeout'


def test_healthy_then_no_data_restart_even_if_pid_alive():
    r = running()
    assert r.healthy(1.1, 100_300_000_000)
    assert not r.healthy(1.1, 101_000_000_000)
    assert r.tick(1.99, True, True) is None
    assert r.tick(2, True, True) == 'stop'
    assert r.state == 'STOPPING'
    assert not r.healthy(2, 100_300_000_000)


@pytest.mark.parametrize('present,alive,reason', [
    (False, True, 'device absent or inaccessible'), (True, False, 'driver exited')])
def test_disappearance_and_process_exit(present, alive, reason):
    r = running()
    assert r.tick(1.1, present, alive) == 'stop'
    assert r.reason == reason
    assert r.tick(100, True, False) is None  # Stop completion required before replacement.
    r.did_stop(100)
    assert r.tick(101.99, True, False) is None
    assert r.tick(102, True, False) == 'start'


def test_replug_does_not_skip_cooldown():
    r = running()
    r.tick(2, False, True)
    r.did_stop(3)
    assert r.tick(4, False, False) is None
    assert r.tick(4.5, True, False) is None
    assert r.tick(5, True, False) == 'start'


@pytest.mark.parametrize('stamp,now,valid', [
    (0, 100_200_000_000, True),
    (99_999_999_999, 100_200_000_000, True),  # old generation
    (100_100_000_000, 101_000_000_000, True),  # stale
    (101_000_000_000, 100_200_000_000, True),  # future
    (100_100_000_000, 100_200_000_000, False),
])
def test_invalid_frames_do_not_prove_liveness(stamp, now, valid):
    r = Recovery()
    r.did_start(0, 100_000_000_000)
    assert not r.receive(stamp, now, 1, valid)
    assert r.last_receive is None
    assert r.state == 'STARTING'


def test_duplicate_out_of_order_and_generation_floor():
    r = running()
    assert not r.receive(100_100_000_000, 100_200_000_000, 1.1)
    assert not r.receive(100_050_000_000, 100_200_000_000, 1.2)
    assert r.last_receive == 1.0
    r.tick(2, True, True)
    assert not r.receive(100_300_000_000, 100_400_000_000, 2.1)
    r.did_stop(3)
    r.did_start(5, 110_000_000_000)
    assert not r.receive(100_400_000_000, 110_100_000_000, 5.1)
    assert r.receive(110_000_000_001, 110_100_000_000, 5.2)
    assert r.generation == 2


def test_clock_jump_does_not_extend_monotonic_deadline():
    r = running()
    assert not r.receive(99_000_000_000, 99_100_000_000, 1.5)
    assert r.tick(2.0, True, True) == 'stop'


def test_closed_does_not_start_or_accept():
    r = running()
    r.state = 'CLOSED'
    assert r.tick(100, True, False) is None
    assert not r.receive(100_300_000_000, 100_400_000_000, 100)


def test_normal_scan_and_no_returns():
    msg = scan()
    assert valid_scan(msg, 'laser')
    msg.intensities = []
    msg.ranges = [math.inf] * 3
    assert valid_scan(msg, 'laser')  # No obstacle is not a transport failure.


@pytest.mark.parametrize('field,bad', [
    ('ranges', []), ('ranges', [math.nan, 1.0, 2.0]),
    ('ranges', [-math.inf, 1.0, 2.0]), ('ranges', [-1.0, 1.0, 2.0]),
    ('intensities', [1.0]), ('intensities', [math.nan, 0.0, 0.0]),
    ('angle_increment', 0.0), ('angle_increment', math.nan),
    ('angle_max', 3.0), ('range_max', 0.01),
    ('scan_time', 0.0), ('time_increment', -1.0),
])
def test_malformed_scan(field, bad):
    msg = scan()
    setattr(msg, field, bad)
    assert not valid_scan(msg, 'laser')


def test_wrong_frame_and_invalid_timestamp():
    msg = scan()
    assert not valid_scan(msg, 'base_link')
    msg.header.stamp.nanosec = 1_000_000_000
    assert not valid_scan(msg, 'laser')
