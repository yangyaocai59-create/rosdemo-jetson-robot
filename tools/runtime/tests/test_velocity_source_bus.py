"""Task detach never destroys a subscription while ROS may be taking it."""
from pathlib import Path
import sys
import threading
from types import ModuleType,SimpleNamespace as S
import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'src/rosdemo_motion_guard'))
from rosdemo_motion_guard.source_adapter import RosNavigationSource


class Node:
    def __init__(self):self.subscriptions=[]
    def resolve_topic_name(self,name):return name
    def create_subscription(self,kind,topic,callback,qos):
        value=S(callback=callback,topic=topic);self.subscriptions.append(value);return value
    def destroy_subscription(self,subscription):
        pytest.fail('task cleanup destroyed a runtime-owned ROS subscription')


@pytest.fixture
def ros_types(monkeypatch):
    messages=ModuleType('rosdemo_task_interfaces.msg');messages.VelocitySourceSample=S
    monkeypatch.setitem(sys.modules,'rosdemo_task_interfaces.msg',messages)
    qos=ModuleType('rclpy.qos');qos.QoSProfile=lambda **kwargs:kwargs
    qos.ReliabilityPolicy=S(BEST_EFFORT=1);qos.HistoryPolicy=S(KEEP_LAST=1);qos.DurabilityPolicy=S(VOLATILE=1)
    monkeypatch.setitem(sys.modules,'rclpy.qos',qos)


def ingress(session):
    rows=[];stops=[]
    return S(receipt={'source_session':session},raw=lambda *args:rows.append(args),
             retire=lambda reason='RETIRED':stops.append(reason)),rows,stops


def sample(instance,session):
    return S(schema_version=1,tap_instance_id=instance,source_session=session,source_kind='raw',
        source_sequence=0,publisher_gid=[0]*23+[1],source_timestamp_ns=1000,
        velocity=S(linear=S(x=0.,y=0.,z=0.),angular=S(x=0.,y=0.,z=0.)))


def test_repeated_sessions_reuse_one_subscription_and_old_samples_do_not_reach_new_owner(ros_types):
    node=Node();previous=None
    for i in range(50):
        target,rows,stops=ingress('session-'+str(i))
        port=RosNavigationSource(node,target,sample_topic='/test/source_bus',tap_instance_id='tap-'+str(i))
        assert len(node.subscriptions)==1
        if previous is not None:node.subscriptions[0].callback(previous)
        assert not rows and not stops
        message=sample(port.instance,target.receipt['source_session']);node.subscriptions[0].callback(message)
        assert len(rows)==1
        port.close();port.close();node.subscriptions[0].callback(message);port.receive(S())
        assert len(stops)==1 and len(rows)==1
        previous=message
    assert node._foundation_velocity_source_buses['/test/source_bus'].port is None


def test_close_during_inflight_callback_waits_for_ingress_and_only_unregisters(ros_types):
    node=Node();target,rows,stops=ingress('session');entered=threading.Event();release=threading.Event()
    def blocked(*args):entered.set();assert release.wait(2);rows.append(args)
    target.raw=blocked
    port=RosNavigationSource(node,target,sample_topic='/test/source_bus',tap_instance_id='tap')
    callback=threading.Thread(target=lambda:node.subscriptions[0].callback(sample('tap','session')))
    closer=threading.Thread(target=port.close)
    callback.start();assert entered.wait(1);closer.start();release.set()
    callback.join(1);closer.join(1)
    assert not callback.is_alive() and not closer.is_alive() and port.closed
    assert len(rows)==1 and len(stops)==1 and len(node.subscriptions)==1
    node.subscriptions[0].callback(sample('tap','session'));assert len(rows)==1


def test_bus_cannot_replace_live_owner_and_topic_registry_is_bounded(ros_types):
    node=Node();target,_,_=ingress('session')
    first=RosNavigationSource(node,target,sample_topic='/test/source0',tap_instance_id='tap')
    with pytest.raises(ValueError,match='already bound'):
        RosNavigationSource(node,target,sample_topic='/test/source0',tap_instance_id='other')
    first.close()
    for i in range(1,8):
        RosNavigationSource(node,target,sample_topic='/test/source'+str(i),tap_instance_id='tap').close()
    with pytest.raises(ValueError,match='capacity'):
        RosNavigationSource(node,target,sample_topic='/test/source8',tap_instance_id='tap')
    assert len(node.subscriptions)==8
