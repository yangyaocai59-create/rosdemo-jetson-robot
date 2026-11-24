# Final lease gate preview

Software-integration package. The preview entrypoint publishes only
`/test/foundation/...` and validates remapped names before creating a publisher.
The separate controlled-runtime entrypoint is opt-in code, not an enabled
deployment. Neither entrypoint opens hardware or proves physical stopping.

Build from the full workspace: `setup.py` installs the authoritative modules
from `../../tools/framework` into its own share/core directory. Do not copy this
package alone and silently maintain another copy of those modules.

Importing `rosdemo_motion_guard.node` does not initialize ROS. The optional
preview launch requires an existing private Authority IPC socket, exact boot
and authority generation. No automatic lease grant or boot reconciliation is
performed. See `docs/acceptance/FOUNDATION_NEXT_SIX_SOFTWARE_20261110.md`.

## Source provenance

The local Humble rclpy executor drops MessageInfo and supports a message-only
subscription callback. Source provenance therefore uses the read-only C++
`rosdemo_navigation/velocity_source_tap` with public rclcpp MessageInfo, plus
`rosdemo_task_interfaces/msg/VelocitySourceSample.msg`. The existing RobotTask
Action is unchanged. The tap publishes observations, never Twist commands.

The injected Python `RosNavigationSource` checks the tap/session identity,
per-source sequence, original publisher GID, original DDS source timestamp and
planar finite command. `NavigationIngress` retains raw generation time through
downstream republication. It never reserves, activates or renews a lease.
Producer quiescence and exclusive session binding must be established by the
same trusted runtime before constructing this port. Old/foreign observation
packets invalidate the source; they cannot be relabelled as a new task.

This envelope is a cooperating-process contract, not authentication against a
malicious DDS publisher. The metadata tap is not started by the default launch.
The preview ROS gate rejects real `/cmd_vel` output, including CLI remaps.
Authority IPC v2 additionally requires a Manager-only in-memory capability for
reserve/health/activate/renew. A producer's LeaseReceipt cannot self-renew.

## Controlled final route (not enabled by default)

`lease_guard_controlled` publishes exactly `/cmd_vel`. It requires a matching
live Authority with deployment `controlled_runtime_candidate`, the configured
boot/generation, BOOT_LOCKED or owner-free IDLE, and no existing final publisher.
It refuses to adopt an ACTIVE/RESERVED/DRAINING lease after output restart.
Startup does not grant motion: the Authority remains locked until the trusted
runtime completes independent reconciliation and task preparation.

IPC and graph reads run outside the output timer. Changed/extra publishers,
endpoint replacement, stale snapshots or IPC loss hold zero and invalidate an
already observed session. `/motion_authority/output_state` reports adapter and
graph observations, never wheel-stop proof. The existing PC keyboard already
refuses another command publisher; manual takeover needs its own exclusive
lease and is not enabled by this change.

`navigation.launch.py` defaults to `control_backend=legacy`. Opt-in `lease_v1`
changes the scan guard output to a private intermediate topic and appends this
final adapter; it never creates parallel direct-to-base routes. Authority
socket/generation/boot are required. Final-adapter exit shuts down that navigation
launch without respawn. Default runtime assembly, initialization supervision,
phase-bound zero holding and controlled localization are still required before
enabling this profile. Do not use it as a standalone unlock command.
