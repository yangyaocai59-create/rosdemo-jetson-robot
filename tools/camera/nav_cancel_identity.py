"""Validate a Nav2 cancellation receipt against the exact goal owned here.

A matching acknowledgement is not a terminal result or wheel-stop evidence.
This module has no ROS, device or motion dependencies.
"""
import operator


def _goal_bytes(value):
    try:
        raw = value.uuid
        if len(raw) != 16 or any(isinstance(x, bool) for x in raw):
            return None
        values = [operator.index(x) for x in raw]
        if any(not 0 <= value <= 255 for value in values):
            return None
        result = bytes(values)
        return result if any(result) else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def cancellation_acknowledged(response, goal_id):
    """True only when success and the exact goal appears in goals_canceling."""
    expected = _goal_bytes(goal_id)
    code = getattr(response, 'return_code', None)
    if expected is None or type(code) is not int or code != 0:
        return False
    try:
        return any(_goal_bytes(info.goal_id) == expected for info in response.goals_canceling)
    except (AttributeError, TypeError):
        return False


def navigation_terminal(status):
    """ROS action SUCCEEDED/CANCELED/ABORTED, never wheel-stop evidence."""
    return type(status) is int and status in (4, 5, 6)
