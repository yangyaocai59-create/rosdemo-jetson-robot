import inspect
from types import SimpleNamespace as Obj

import pytest
from sensor_msgs.msg import LaserScan

from rosdemo_lidar.recovery import Recovery
from rosdemo_lidar.supervisor import C1Supervisor


def test_forwarding_preserves_payload_and_source_stamp():
    sent = []
    recovery = Recovery()
    recovery.did_start(0, 100_000_000_000)
    endpoint = Obj(node_name='c1', node_namespace='/test/c1_driver', endpoint_gid=[1]*24)
    stub = Obj(
        driver=Obj(alive=True), present=lambda: True, recovery=recovery,
        raw_topic='/test/_c1_raw_scan', driver_namespace='/test/c1_driver', frame_id='laser',
        get_publishers_info_by_topic=lambda topic: [endpoint],
        get_clock=lambda: Obj(now=lambda: Obj(nanoseconds=100_200_000_000)),
        scan_pub=Obj(publish=sent.append))
    msg = LaserScan()
    msg.header.frame_id = 'laser'
    msg.header.stamp.sec = 100
    msg.header.stamp.nanosec = 100_000_000
    msg.angle_min, msg.angle_max, msg.angle_increment = -1.0, 1.0, 1.0
    msg.range_min, msg.range_max = 0.05, 16.0
    msg.scan_time = 0.1
    msg.ranges = [1.0, float('inf'), 2.0]
    C1Supervisor.on_scan(stub, msg)
    assert sent == [msg] and sent[0] is msg
    assert msg.header.stamp.nanosec == 100_000_000
    C1Supervisor.on_scan(stub, msg)
    assert len(sent) == 1  # Duplicate is never replayed.
    for endpoints in ([], [endpoint, endpoint], [Obj(
            node_name='foreign', node_namespace='/test/c1_driver', endpoint_gid=[1]*24)]):
        stub.get_publishers_info_by_topic = lambda topic: endpoints
        msg.header.stamp.nanosec += 1
        C1Supervisor.on_scan(stub, msg)
        assert len(sent) == 1
    stub.get_publishers_info_by_topic = lambda topic: [endpoint]
    stub.driver.alive = False
    C1Supervisor.on_scan(stub, msg)
    assert len(sent) == 1


def test_humble_subscription_callback_takes_only_message():
    assert list(inspect.signature(C1Supervisor.on_scan).parameters) == ['self', 'msg']


@pytest.mark.parametrize('value,success', [(True, False), (False, True)])
def test_reject_runtime_sim_clock(value, success):
    result = C1Supervisor._reject_sim_time(None, [Obj(name='use_sim_time', value=value)])
    assert result.successful is success
