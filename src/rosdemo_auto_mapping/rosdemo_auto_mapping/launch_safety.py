"""Fail closed on unexpected exits; do not re-emit normal shutdown events."""
from launch.actions import EmitEvent
from launch.events import Shutdown


def shutdown_on_unexpected_exit(reason):
    def on_exit(event,context):
        if context.is_shutdown:return []
        return [EmitEvent(event=Shutdown(reason=reason))]
    return on_exit
