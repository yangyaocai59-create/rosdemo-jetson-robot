"""Deterministic local provider for exercising the proposal contract."""

_COMMANDS = {
    '开始建图': {'kind':'plan','action':'map_room'},
    '查询状态': {'kind':'plan','action':'status'},
    '取消任务': {'kind':'plan','action':'cancel'},
    '返回出发点': {'kind':'plan','action':'return_home'},
    '找瓶子并拍照': {'kind':'plan','action':'find_object','target':'bottle'},
    '找苹果并拍照': {'kind':'plan','action':'find_object','target':'apple'},
    '找杯子并拍照': {'kind':'plan','action':'find_object','target':'cup'},
    '找书并拍照': {'kind':'plan','action':'find_object','target':'book'},
}


def propose(text, _context, _cancel):
    # Exact, intentionally narrow phrases. No arbitrary text becomes a command.
    value = _COMMANDS.get(text)
    return dict(value) if value else {'kind':'clarify','code':'ambiguous'}
