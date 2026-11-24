"""Typed controlled pose change, reusable with fake/native trusted callbacks.

The default assurance remains cooperative-only. A real deployment must remap
all pose/reset/map-load entrypoints, collect fresh physical stop evidence and
integrate authority revocation before enabling any native forwarding.
"""
import copy
import math


class ControlledPoseChange:
    def __init__(self, context_authority, *, stop_evidence, apply_pose, verify_localization):
        self.context = context_authority
        self.stop_evidence = stop_evidence
        self.apply_pose = apply_pose
        self.verify_localization = verify_localization

    def execute(self, pose):
        if not isinstance(pose, dict) or set(pose) != {'frame', 'x', 'y', 'yaw'} or pose['frame'] != 'map':
            raise ValueError('explicit map pose required')
        for name in ('x', 'y', 'yaw'):
            value = pose[name]
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError('finite pose required')
        frozen = copy.deepcopy(pose)
        ticket = self.context.begin_change('initial_pose')
        stop = self.stop_evidence(ticket)
        applied = self.context.apply(ticket, stopped_verified=stop.get('stopped_verified'),
            producer_quiescent=stop.get('producer_quiescent'), operation=lambda: self.apply_pose(frozen))
        facts = self.verify_localization(ticket, applied)
        return self.context.verify(ticket, **facts)
