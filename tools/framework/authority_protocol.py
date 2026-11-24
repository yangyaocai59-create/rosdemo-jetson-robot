"""Versioned local authority contracts. Importing this module has no IO effects."""
import hashlib
import json
import math
import re

MAX_PACKET = 16384


class AuthorityError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def identifier(value, name='identity'):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', value) is None:
        raise ValueError('invalid '+name)
    return value


def number(value, name, *, minimum=0, maximum=None):
    try: finite = type(value) in (int, float) and math.isfinite(value)
    except (OverflowError, ValueError): finite = False
    if not finite or value < minimum or (maximum is not None and value > maximum):
        raise ValueError('invalid '+name)
    return value


def integer(value, name, *, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError('invalid '+name)
    return value


def json_copy(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    if len(raw.encode()) > MAX_PACKET:
        raise ValueError('contract too large')
    return json.loads(raw)


def digest(value):
    return hashlib.sha256(json.dumps(json_copy(value), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def exact(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('invalid contract fields')
    return value


def context(value):
    fields = ('robot_id', 'boot_id', 'service_generation', 'localization_epoch', 'release_id', 'policy_digest')
    exact(value, fields)
    return {name: identifier(value[name], name) for name in fields}


def encode(value):
    return json.dumps(json_copy(value), separators=(',', ':'), allow_nan=False).encode()


def decode(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_PACKET:
        raise ValueError('invalid packet size')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    return json_copy(json.loads(raw, object_pairs_hook=pairs,
                                parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON'))))
