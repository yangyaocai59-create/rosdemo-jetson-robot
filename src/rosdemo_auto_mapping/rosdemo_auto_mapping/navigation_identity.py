"""Load canonical installed identity helpers; no ROS clients or motion grant.

Source lives in tools/skills and tools/framework. setup.py copies these exact
files into this package's installed shared core, as the Guard already does.
The release freezer seals it; this loader verifies import paths, not memory.
An unexpected cached module/overlay is rejected before any goal is submitted.
"""
from pathlib import Path
import sys

CORE_MODULES={
    'framework.errors':'framework/errors.py',
    'framework.authority_protocol':'framework/authority_protocol.py',
    'framework.navigation_observation':'framework/navigation_observation.py',
    'framework.mapping_execution':'framework/mapping_execution.py',
    'framework.execution_health':'framework/execution_health.py',
    'framework.mapping_result':'framework/mapping_result.py',
    'skills.navigation_goal':'skills/navigation_goal.py',
    'skills.navigation_transport':'skills/navigation_transport.py',
}


def load_navigation_transport_type(core_root=None):
    if core_root is None:
        from ament_index_python.packages import get_package_share_directory
        core_root=Path(get_package_share_directory('rosdemo_auto_mapping'))/'core'
    root=Path(core_root).absolute()
    if root.is_symlink() or not root.is_dir():raise RuntimeError('Installed navigation identity core unavailable; rebuild the mapping package')
    root=root.resolve()
    def checked(name,relative):
        expected=root/relative
        if not expected.is_file() or any(p.is_symlink() for p in (expected,expected.parent)):
            raise RuntimeError('Installed navigation identity component missing or unsafe: '+name)
        loaded=sys.modules.get(name)
        if loaded is not None:
            actual=getattr(loaded,'__file__',None)
            if actual is None or Path(actual).resolve()!=expected:
                raise RuntimeError('Mixed navigation identity module: '+name)
    for name,relative in CORE_MODULES.items():checked(name,relative)
    if str(root) not in sys.path:sys.path.insert(0,str(root))
    from skills.navigation_transport import NavigationTransport
    # Includes lazy control_observation dependencies, so they cannot silently
    # resolve from a different namespace root at a later health report.
    import framework.navigation_observation
    import framework.mapping_execution
    import framework.execution_health
    import framework.mapping_result
    for name,relative in CORE_MODULES.items():checked(name,relative)
    return NavigationTransport


def load_mapping_execution_projector(core_root=None):
    load_navigation_transport_type(core_root)
    from framework.mapping_execution import mapping_execution_observation
    return mapping_execution_observation


def load_execution_health_sender(core_root=None):
    load_navigation_transport_type(core_root)
    from framework.execution_health import ExecutionHealthSender
    return ExecutionHealthSender
