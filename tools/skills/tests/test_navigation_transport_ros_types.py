"""Actual installed ROS message/Future/goal-handle types, no ROS initialization.

Only a fake action transport is used. No node, daemon, publisher or device is
created. This catches differences hidden by SimpleNamespace-only fixtures.
"""
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'camera'))
from rclpy.action.client import ClientGoalHandle
from rclpy.task import Future
from nav2_msgs.action import NavigateToPose
from unique_identifier_msgs.msg import UUID
from action_msgs.msg import GoalInfo
from action_msgs.srv import CancelGoal
from nav_cancel_identity import _goal_bytes, cancellation_acknowledged
from search_cleanup import cancel_navigation
from skills.navigation_transport import NavigationTransport


class Transport:
    def __init__(self):
        self.result = Future()
        self.goal_id = None
    def send_goal_async(self, goal, *, goal_uuid):
        self.goal_id = goal_uuid
        future = Future()
        response = NavigateToPose.Impl.SendGoalService.Response(accepted=True)
        future.set_result(ClientGoalHandle(self, goal_uuid, response))
        return future
    def _get_result_async(self, handle):
        assert handle.goal_id == self.goal_id
        return self.result
    def _cancel_goal_async(self, handle):
        assert handle.goal_id == self.goal_id
        reply = CancelGoal.Response(return_code=0, goals_canceling=[GoalInfo(goal_id=handle.goal_id)])
        future = Future(); future.set_result(reply)
        return future


def owner(client):
    return NavigationTransport(client, task_id='real-types-task',
        make_goal_id=lambda: UUID(uuid=list(range(16))), goal_bytes=_goal_bytes)


def test_real_future_goal_handle_and_uuid_work_without_starting_ros(monkeypatch):
    import rclpy
    monkeypatch.setattr(rclpy, 'init', lambda *a, **kw: (_ for _ in ()).throw(AssertionError('ROS init forbidden')))
    client = Transport(); wrapped = owner(client)
    future = wrapped.send_goal_async(NavigateToPose.Goal())
    handles = []
    future.add_done_callback(lambda f: handles.append(f.result()))
    handle = future.result()
    assert handles == [handle]
    assert bytes(handle.goal_id.uuid).hex() == wrapped.report()['current']['identity'][2]
    reply = handle.cancel_goal_async(); assert reply.done() and not reply.cancelled()
    assert cancellation_acknowledged(reply.result(), handle.goal_id)
    assert not wrapped.report()['current']['navigation_terminal']
    client.result.set_result(NavigateToPose.Impl.GetResultService.Response(status=5))
    assert handle.get_result_async().result().status == 5
    row = wrapped.report()['current']
    assert row['navigation_result'] == 'cancelled' and row['stopped_verified'] is None


def test_existing_cleanup_can_consume_wrapped_actual_ros_futures():
    client = Transport(); wrapped = owner(client)
    handle = wrapped.send_goal_async(NavigateToPose.Goal()).result()
    def spin(future, **kwargs):
        if not future.done():
            client.result.set_result(NavigateToPose.Impl.GetResultService.Response(status=5))
    assert cancel_navigation(handle, spin) == 5
    assert wrapped.report()['current']['cancel_accepted'] is True
    assert wrapped.report()['stopped_verified'] is None
