from pathlib import Path
import sys
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nav_cancel_identity import cancellation_acknowledged


def goal(value):
    return Obj(uuid=list(value))


def response(ids, code=0):
    return Obj(return_code=code, goals_canceling=[Obj(goal_id=goal(x)) for x in ids])


def test_only_the_owned_goal_acknowledgement_counts():
    owned = bytes(range(16))
    other = bytes(range(1, 17))
    assert cancellation_acknowledged(response([other, owned]), goal(owned))
    assert not cancellation_acknowledged(response([other]), goal(owned))
    assert not cancellation_acknowledged(response([owned], code=1), goal(owned))
    assert not cancellation_acknowledged(response([owned], code=False), goal(owned))
    assert not cancellation_acknowledged(response([]), goal(owned))


def test_missing_malformed_or_zero_identifiers_are_not_acknowledgements():
    owned = bytes(range(16))
    assert not cancellation_acknowledged(None, goal(owned))
    assert not cancellation_acknowledged(response([owned]), None)
    assert not cancellation_acknowledged(response([owned]), goal(bytes(16)))
    assert not cancellation_acknowledged(Obj(return_code=0, goals_canceling=[Obj()]), goal(owned))
    assert not cancellation_acknowledged(Obj(return_code=0, goals_canceling=None), goal(owned))
    assert not cancellation_acknowledged(response([owned]), Obj(uuid=[True]*16))
