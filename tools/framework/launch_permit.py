"""Supported pre-exec barrier for the existing single task manager.

The inherited pipe implementation is shared with its historical isolated
candidate. A trusted launcher/operation is fixed before spawn; a child waits
until the manager has registered its exact process and persisted preparation.

Permit grant is irreversible. This is not a motion lease, global ROS arbiter,
parent-death stop, or proof of wheel stopping. Post-grant cancellation continues
through the existing executor, independent supervisor and stop checks.
"""
from framework.bound_spawn_gate_candidate import BoundSpawnGate


class LaunchPermit(BoundSpawnGate):
    """One fixed child and one pre-exec permit; no new motion entry point."""
