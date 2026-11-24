#!/usr/bin/env python3
"""Fixed mock worker. Never imports ROS or accesses a task service."""
import json
from pathlib import Path
import sys

# -I removes mutable PYTHONPATH/user site; only this known package parent is added.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from framework.authority_protocol import decode, encode, MAX_PACKET, exact
from planning.mock import propose


def main():
    request = decode(sys.stdin.buffer.read(MAX_PACKET+1))
    exact(request, ('text', 'context'))
    if not isinstance(request['text'], str) or not 0 < len(request['text']) <= 512:
        raise ValueError('invalid text')
    from threading import Event
    result = propose(request['text'], request['context'], Event())
    sys.stdout.buffer.write(encode(result))


if __name__ == '__main__': main()
