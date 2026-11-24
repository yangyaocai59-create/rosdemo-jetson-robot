"""Fixed, installed new-map component for MappingPreparationOwner.

Launch only the async SLAM executable, never a shell, a robot bringup, a
controller or an explorer. The existing owner is the sole caller/reaper. An
installed manifest is trusted deployment input, not an HTTP capability or a
proof that a running process loaded its libraries. No device is opened here
until the owner's explicit prepare operation calls spawn_paused.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading

import yaml

from framework.authority_protocol import AuthorityError, identifier
from framework.installed_release import attest_executable
from tasks.mapping_process import finish_mapping_child


EXECUTABLE = 'slam_toolbox/lib/slam_toolbox/async_slam_toolbox_node'
PARAMETERS = 'rosdemo_exploration/share/rosdemo_exploration/config/mapper_exploration.yaml'
PATCH = 'slam_toolbox/share/slam_toolbox/rosdemo_runtime_patch.json'
TASK_EXECUTABLE = 'rosdemo_auto_mapping/lib/rosdemo_auto_mapping/room_mapper_managed'
# Fixed fresh-room profile, shared with the default room session planner.
# This is not a caller-supplied ROS argument surface. A room requesting another
# observation rate must be refused until that profile is explicitly supported.
ROOM_OVERRIDES = (('resolution', 0.05), ('minimum_time_interval', 1.0),
                  ('minimum_travel_distance', 0.0), ('occupancy_temporal_clearing', False))
ENV_KEYS = frozenset(('HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'PATH',
    'LD_LIBRARY_PATH', 'AMENT_PREFIX_PATH', 'ROS_DISTRO', 'ROS_VERSION',
    'ROS_PYTHON_VERSION', 'ROS_DOMAIN_ID', 'ROS_LOCALHOST_ONLY',
    'RMW_IMPLEMENTATION', 'FASTRTPS_DEFAULT_PROFILES_FILE',
    'FASTDDS_DEFAULT_PROFILES_FILE', 'ROS_LOG_DIR'))


class _UniqueLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise ValueError('distinct string parameter keys required')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def fresh_parameters(data, patch):
    """Reject old graph startup and alternate node/wildcard parameter scopes."""
    value = yaml.load(data, Loader=_UniqueLoader)
    if (not isinstance(value, dict) or set(value) != {'slam_toolbox'}
            or not isinstance(value['slam_toolbox'], dict)
            or set(value['slam_toolbox']) != {'ros__parameters'}):
        raise ValueError('one fixed SLAM parameter scope required')
    params = value['slam_toolbox']['ros__parameters']
    if not isinstance(params, dict):
        raise ValueError('SLAM parameters required')
    fixed = dict(use_sim_time=False, mode='mapping', map_frame='map', odom_frame='odom',
                 base_frame='base_footprint', scan_topic='/scan', enable_interactive_mode=False)
    if any(type(params.get(k)) is not type(v) or params[k] != v for k, v in fixed.items()):
        raise ValueError('fixed new-map frames, clock and noninteractive mode required')
    if {'map_file_name', 'map_start_pose', 'map_start_at_dock'} & params.keys():
        raise ValueError('saved graph or startup pose forbidden for a new map')
    features = patch.get('features') if isinstance(patch, dict) else None
    if not isinstance(features, list) or not all(isinstance(x, str) for x in features):
        raise ValueError('installed SLAM runtime patch features required')
    required = {key for key in ('restamp_tf', 'check_min_dist_and_heading_precisely',
                                'occupancy_grid_snapshot', 'occupancy_temporal_clearing')
                if params.get(key) is True}
    if 'occupancy_temporal_clearing' in required:
        required.remove('occupancy_temporal_clearing')
        required.add('observed_temporal_occupancy_clearing')
    if params.get('occupancy_grid_snapshot') is True:
        required.add('independent_map_publication')
    if params.get('publish_graph', True) is False or params.get('occupancy_render_threads', 1) != 1:
        required.add('bounded_parallel_occupancy_render')
    if not required.issubset(features):
        raise ValueError('installed SLAM does not declare required runtime patch features')
    return copy.deepcopy(params)


def fixed_environment(value):
    # This is a copied, explicit deployment environment. Never inherit ambient
    # ROS_ARGS/namespace, preload, Python hooks, credentials or shell startup.
    if (not isinstance(value, dict) or not set(value) <= ENV_KEYS
            or any(not isinstance(v, str) or '\0' in v for v in value.values())):
        raise ValueError('explicit allowlisted ROS environment required')
    domain = value.get('ROS_DOMAIN_ID', '')
    if (not domain.isascii() or not domain.isdecimal() or not 0 <= int(domain) <= 232
            or value.get('ROS_LOCALHOST_ONLY') not in ('0', '1')
            or value.get('RMW_IMPLEMENTATION') != 'rmw_fastrtps_cpp'):
        raise ValueError('explicit ROS domain, locality and Fast DDS required')
    return dict(value)


def parameter_digest(parameters):
    return hashlib.sha256(json.dumps(parameters, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


class InstalledMappingComponent:
    def __init__(self, manifest, *, environment, log_path, spawn=subprocess.Popen,
                 finish=finish_mapping_child):
        if not callable(spawn) or not callable(finish):
            raise ValueError('owned spawn and cleanup ports required')
        self.manifest = copy.deepcopy(manifest)
        self.environment = fixed_environment(environment)
        self.log_path = Path(log_path)
        if not self.log_path.is_absolute():
            raise ValueError('absolute per-session log path required')
        self.spawn, self.finish = spawn, finish
        self.lock = threading.Lock()
        self.attempted = False
        self.process = None
        self.stream = None
        self.session = None
        self.command = None
        self.private_prefix = None
        self.attestation = self._verify()

    def _verify(self):
        receipt = attest_executable(self.manifest, 'new_map_slam', EXECUTABLE)
        root = Path(self.manifest['install_prefix'])
        rows = self.manifest['installed_files']
        contents = {}
        for relative in (PARAMETERS, PATCH):
            if relative not in rows or rows[relative]['bytes'] > 65536:
                raise ValueError('bounded installed mapping configuration required')
            with (root / relative).open('rb') as stream:
                data = stream.read(65537)
            if len(data) > 65536 or hashlib.sha256(data).hexdigest() != rows[relative]['sha256']:
                raise ValueError('installed mapping configuration changed')
            contents[relative] = data
        parameters = fresh_parameters(contents[PARAMETERS], json.loads(contents[PATCH]))
        parameters.update(ROOM_OVERRIDES)
        return dict(receipt, parameters_sha256=rows[PARAMETERS]['sha256'],
                    patch_sha256=rows[PATCH]['sha256'],
                    effective_parameters_sha256=parameter_digest(parameters),
                    fixed_parameter_overrides=dict(ROOM_OVERRIDES))

    def verify_session_parameters(self, data):
        """Compare a planned session to this component without spawning it.

        A positive result is only configuration compatibility; the original
        Runtime must still verify its live session and grant control separately.
        """
        if not isinstance(data, bytes) or len(data) > 65536:
            raise ValueError('bounded session mapper parameters required')
        receipt = self._verify()
        if receipt != self.attestation:
            raise AuthorityError('MAPPING_COMPONENT_INSTALL_CHANGED')
        patch = json.loads((Path(self.manifest['install_prefix']) / PATCH).read_bytes())
        parameters = fresh_parameters(data, patch)
        if parameter_digest(parameters) != receipt['effective_parameters_sha256']:
            raise AuthorityError('MAPPING_SESSION_PARAMETERS_MISMATCH')
        return receipt['effective_parameters_sha256']

    def task_session_evidence(self, directory, session_id):
        """Read a task snapshot against this installed component, without IO locks.

        This is NOT a launch grant or Nav2 readiness. Runtime must bracket this
        potentially slow inventory with checks of its original process/context.
        Nav2 must separately attest that it loaded the returned nav2 digest.
        """
        from framework.mapping_execution import mapping_execution_artifact
        from rosdemo_auto_mapping.session_plan import load_session_plan
        from rosdemo_auto_mapping.managed_executor import load_prepared_session
        _, files = load_session_plan(Path(directory))
        binding = mapping_execution_artifact(dict(kind='prepared_mapping',
            session_directory=str(directory), mapping_session_id=session_id,
            session_sha256=hashlib.sha256(files['session.json']).hexdigest()))
        # Use the executor's same mode/resume/autostart checks, not a second
        # interpretation of the session contract. A change during these reads
        # is rejected by the parent's fixed session digest.
        _, files = load_prepared_session(binding)
        parameters = self.verify_session_parameters(files['mapper.yaml'])
        executable = attest_executable(self.manifest, 'mapping_task', TASK_EXECUTABLE)
        return dict(execution_artifact=binding, task_executable=executable,
                    mapper_effective_parameters_sha256=parameters,
                    navigation_parameters_sha256=hashlib.sha256(files['nav2.yaml']).hexdigest(),
                    navigation_loaded_verified=False, motion_authorized=False)

    def spawn_paused(self, session):
        identifier(session)
        with self.lock:
            if self.attempted:
                raise AuthorityError('MAPPING_COMPONENT_ALREADY_ATTEMPTED')
            self.attempted = True
            self.session = session
        receipt = self._verify()
        if receipt != self.attestation:
            raise AuthorityError('MAPPING_COMPONENT_INSTALL_CHANGED')
        from rosdemo_localization_context.endpoints import native_remappings
        prefix = '/foundation/native_mapping/session_' + hashlib.sha256(session.encode()).hexdigest()[:32]
        command = [receipt['executable'], '--ros-args', '--params-file',
                   str(Path(self.manifest['install_prefix']) / PARAMETERS), '-r', '__node:=slam_toolbox',
                   '-r', '__ns:=/']
        for name, value in ROOM_OVERRIDES:
            command.extend(('-p', name + ':=' + json.dumps(value, allow_nan=False)))
        for public, private in native_remappings(prefix):
            command.extend(('-r', public + ':=' + private))
        # The unique log must exist BEFORE spawn. Keep its parent descriptor
        # until verified cleanup; no post-Popen IO may hide a returned handle.
        fd = os.open(self.log_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        self.stream = os.fdopen(fd, 'wb')
        self.command = command
        self.private_prefix = prefix
        process = self.spawn(command, env=dict(self.environment), stdin=subprocess.DEVNULL,
                             stdout=self.stream, stderr=subprocess.STDOUT, close_fds=True,
                             start_new_session=True, cwd=str(Path(self.manifest['install_prefix'])))
        self.process = process
        return process

    def finish_owned(self, process):
        # MappingPreparationOwner is the only caller; this is not another
        # reaper thread. A numeric PID or another Popen is never accepted.
        if process is not self.process:
            raise AuthorityError('MAPPING_COMPONENT_PROCESS_MISMATCH')
        result = self.finish(process)
        if isinstance(result, dict) and result.get('cleanup_verified') is True:
            if self.stream is not None:
                self.stream.close()
                self.stream = None
        return result

    def snapshot(self):
        with self.lock:
            return dict(component='new_map_slam', session_id=self.session, attempted=self.attempted,
                        registered_process_id=getattr(self.process, 'pid', None),
                        command=copy.deepcopy(self.command), log=str(self.log_path),
                        native_private_prefix=self.private_prefix,
                        attestation=copy.deepcopy(self.attestation), motion_authorized=False,
                        scope='one_installed_async_mapper_only')

    def preparation_owner(self, *, boot_id, ready_probe, zero_supplier, invalidate_context,
                          clock, timeout_s=25.):
        """Build the existing owner; never treat process existence as ready."""
        from runtime.mapping_preparation import MappingPreparationOwner
        return MappingPreparationOwner(boot_id=boot_id, spawn_paused=self.spawn_paused,
            ready_probe=ready_probe, zero_supplier=zero_supplier, invalidate_context=invalidate_context,
            finish=self.finish_owned, clock=clock, timeout_s=timeout_s)
