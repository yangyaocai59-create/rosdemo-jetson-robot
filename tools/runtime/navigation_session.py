"""One Runtime-owned, installed Nav2 source session; never owns final velocity.

The original Runtime provides fresh mapping identity, independent zero facts
and read-only graph/lifecycle observations. There is no CLI, automatic retry,
task submission, goal client or background reaper here. Parameter-file proof
is deliberately separate from proof of effective parameters in running nodes.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time

from framework.authority_protocol import AuthorityError, identifier, number
from framework.installed_release import attest_executable
from runtime.control_observations import endpoint
from runtime.mapping_component import fixed_environment
from runtime.navigation_observer import NODES, expected_parameters, verify_parameters
from tasks.mapping_process import finish_mapping_child

EXECUTABLE = 'rosdemo_navigation/lib/rosdemo_navigation/nav2_managed_container'
LAUNCH = 'rosdemo_navigation/share/rosdemo_navigation/launch/navigation.launch.py'
PROFILE = 'rosdemo_navigation/share/rosdemo_navigation/config/fastdds_udp.xml'
MARKER = 'rosdemo_navigation/share/rosdemo_navigation/navigation_owner_api.json'
CAPABILITY = dict(schema_version=1, backend='lease_source_v1', final_output_owned=False,
                  scan_output='/navigation/cmd_vel_scan_guarded')


def session_environment(value, manifest):
    """Explicit Humble environment, without unrelated workspace/Python overlays."""
    value = fixed_environment(value)
    root = Path(manifest['install_prefix'])
    packages = sorted(manifest['expected_packages'])
    prefixes = [root/identifier(p, 'installed package') for p in packages]
    ros = Path('/opt/ros/humble')
    version = f'python{sys.version_info.major}.{sys.version_info.minor}'
    python = [p/'lib'/version/'site-packages' for p in prefixes]
    python += [ros/'lib'/version/'site-packages', ros/'local/lib'/version/'dist-packages']
    libraries = [p/'lib' for p in prefixes]
    libraries += [ros/'lib/aarch64-linux-gnu', ros/'lib', ros/'opt/rviz_ogre_vendor/lib']
    value.update(AMENT_PREFIX_PATH=':'.join(map(str, prefixes+[ros])),
        PYTHONPATH=':'.join(str(p) for p in python if p.is_dir()),
        LD_LIBRARY_PATH=':'.join(str(p) for p in libraries if p.is_dir()),
        PATH='/usr/bin:/bin:/opt/ros/humble/bin', PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
        FASTRTPS_DEFAULT_PROFILES_FILE=str(root/PROFILE))
    value.pop('FASTDDS_DEFAULT_PROFILES_FILE', None)
    return value


class OwnedNavigationSession:
    def __init__(self, manifest, mapping_evidence, *, environment, log_path,
                 context_check, zero_check, ready_probe, spawn=subprocess.Popen,
                 finish=finish_mapping_child, clock=time.monotonic, timeout_s=45.):
        if not all(callable(p) for p in (context_check, zero_check, ready_probe, spawn, finish)):
            raise ValueError('original Runtime context/zero/observation/ownership ports required')
        self.manifest = copy.deepcopy(manifest)
        self.evidence = copy.deepcopy(mapping_evidence)
        self.context_check, self.zero, self.probe = context_check, zero_check, ready_probe
        self.spawn, self.finish, self.clock = spawn, finish, clock
        self.timeout = number(timeout_s, 'navigation preparation timeout', minimum=.01, maximum=60.)
        self.environment = session_environment(environment, self.manifest)
        self.path = Path(log_path)
        if not self.path.is_absolute() or self.path.name in ('', '.', '..'):
            raise ValueError('absolute unique navigation log path required')
        self.config_path = self.path.with_name(self.path.name+'.params.yaml')
        self.session = secrets.token_hex(16)
        self.lock = threading.RLock(); self.cancel_event = threading.Event()
        self.state = 'NEW'; self.reason = None; self.process = None; self.stream = None
        self.spawn_attempted = False; self.spawn_returned = False; self.working = False
        self.cleanup = None; self.observation = None; self.started = None; self.last_now = None
        self.attestation = self._verify_install()
        expected = self.evidence['task_executable']['installed_tree_digest']
        if expected != self.manifest['installed_tree_digest']:
            raise AuthorityError('NAVIGATION_MAPPING_RELEASE_MISMATCH')
        self.parameter_expectations = expected_parameters(self._configuration(), self.manifest['install_prefix'])

    def _now(self):
        now = number(self.clock(), 'navigation session time')
        with self.lock:
            if self.last_now is not None and now < self.last_now:
                raise AuthorityError('NAVIGATION_SESSION_CLOCK_REGRESSED')
            self.last_now = now
        return now

    def _verify_install(self):
        receipt = attest_executable(self.manifest, 'navigation_source', EXECUTABLE)
        root = Path(self.manifest['install_prefix']); rows = self.manifest['installed_files']
        for package in ('rosdemo_navigation', 'rosdemo_motion_guard'):
            if (package not in self.manifest['expected_packages'] or
                    f'{package}/share/ament_index/resource_index/packages/{package}' not in rows):
                raise ValueError('installed navigation dependency missing: '+package)
        for name in (LAUNCH, PROFILE, MARKER):
            if name not in rows or rows[name]['bytes'] > 131072:
                raise ValueError('bounded installed navigation artifact required')
            with (root/name).open('rb') as stream: data = stream.read(131073)
            if len(data) > 131072 or hashlib.sha256(data).hexdigest() != rows[name]['sha256']:
                raise ValueError('navigation installation changed')
            if name == MARKER:
                def unique(pairs):
                    value = {}
                    for key, item in pairs:
                        if key in value: raise ValueError('duplicate navigation capability field')
                        value[key] = item
                    return value
                value = json.loads(data, object_pairs_hook=unique)
                if (not isinstance(value, dict) or value != CAPABILITY or
                        any(type(value[k]) is not type(v) for k,v in CAPABILITY.items())):
                    raise ValueError('installed source-only navigation capability required')
        return receipt

    def _configuration(self):
        from rosdemo_auto_mapping.managed_executor import load_prepared_session
        _, files = load_prepared_session(self.evidence['execution_artifact'])
        data = files['nav2.yaml']
        if hashlib.sha256(data).hexdigest() != self.evidence['navigation_parameters_sha256']:
            raise AuthorityError('NAVIGATION_SESSION_CONFIG_CHANGED')
        return data

    def _context(self):
        current = self.context_check()
        stable = lambda v: {k:x for k,x in v.items() if k != 'map_revision'}
        if not isinstance(current, dict) or stable(current) != stable(self.evidence['localization_context']):
            raise AuthorityError('NAVIGATION_MAPPING_CONTEXT_CHANGED')
        return current

    def _zero(self):
        # No boolean shortcut: zero output, independent wheels and source are
        # distinct observations, all collected AFTER this check was requested.
        began = self._now()
        value = self.zero(self.session)
        now = self._now()
        if (not isinstance(value, dict) or set(value) != {'navigation_session_id',
                'generated_monotonic_s', 'final_output_zero', 'wheels_stopped', 'producer_quiescent'}
                or value['navigation_session_id'] != self.session
                or any(value[k] is not True for k in ('final_output_zero','wheels_stopped','producer_quiescent'))):
            raise AuthorityError('NAVIGATION_ZERO_UNCONFIRMED')
        stamp = number(value['generated_monotonic_s'], 'navigation zero timestamp')
        if not began <= stamp <= now or now-stamp > .2:
            raise AuthorityError('NAVIGATION_ZERO_STALE')

    def _check(self, *, preparing=False):
        if self.cancel_event.is_set(): raise AuthorityError('NAVIGATION_SESSION_CANCELLED')
        now = self._now()
        if preparing and (now-self.started >= self.timeout or time.monotonic()-self.wall_started >= self.timeout):
            raise AuthorityError('NAVIGATION_PREPARATION_TIMEOUT')
        self._context()
        with self.lock:
            if self.process is not None and self.process.poll() is not None:
                raise AuthorityError('NAVIGATION_SOURCE_EXITED')
        # Context ports may be slow. Returning from one does not renew the
        # original deadline, nor erase a concurrent cancellation request.
        now = self._now()
        if self.cancel_event.is_set(): raise AuthorityError('NAVIGATION_SESSION_CANCELLED')
        if preparing and (now-self.started >= self.timeout or time.monotonic()-self.wall_started >= self.timeout):
            raise AuthorityError('NAVIGATION_PREPARATION_TIMEOUT')

    def _observe(self, *, preparing):
        self._check(preparing=preparing)
        began = self._now()
        value = self.probe(self.session, self.process.pid)
        self._check(preparing=preparing)
        if value is None: return False
        if (not isinstance(value, dict) or set(value) != {'navigation_session_id', 'generated_monotonic_s',
                'startup_ready', 'lifecycle_states', 'source_endpoints', 'parameter_values'}
                or value['navigation_session_id'] != self.session or value['startup_ready'] is not True
                or not isinstance(value['lifecycle_states'], dict) or set(value['lifecycle_states']) != set(NODES)
                or any(type(v) is not int or v != 3 for v in value['lifecycle_states'].values())
                or not isinstance(value['source_endpoints'], dict) or set(value['source_endpoints']) != {'raw','guarded'}):
            raise AuthorityError('NAVIGATION_OBSERVATION_INVALID')
        stamp = number(value['generated_monotonic_s'], 'navigation observation time')
        if not began <= stamp <= self._now() or self._now()-stamp > .5:
            raise AuthorityError('NAVIGATION_OBSERVATION_STALE')
        ids = {k:endpoint(v) for k,v in value['source_endpoints'].items()}
        if len(set(ids.values())) != 2: raise AuthorityError('NAVIGATION_ENDPOINTS_INVALID')
        if self.observation is not None and ids != self.observation['source_endpoints']:
            raise AuthorityError('NAVIGATION_ENDPOINTS_CHANGED')
        verify_parameters(self.parameter_expectations,value['parameter_values'])
        with self.lock: self.observation = copy.deepcopy(value)
        return True

    def prepare(self):
        with self.lock:
            if self.state != 'NEW': raise AuthorityError('NAVIGATION_SESSION_ALREADY_ATTEMPTED')
            self.state = 'PREPARING'; self.working = True
        try:
            self.started = self._now(); self.wall_started = time.monotonic()
            self._check(preparing=True)
            if self._verify_install() != self.attestation:
                raise AuthorityError('NAVIGATION_INSTALL_CHANGED')
            data = self._configuration()
            self._check(preparing=True); self._zero(); self._check(preparing=True)
            # Own a private, non-overwritten copy: later edits to task files
            # cannot silently change what this launch is told to read.
            fd = os.open(self.config_path, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o400)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            fd = os.open(self.path, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            self.stream = os.fdopen(fd, 'wb')
            self._check(preparing=True)
            command = ['/usr/bin/python3', '-s', '/opt/ros/humble/bin/ros2', 'launch',
                str(Path(self.manifest['install_prefix'])/LAUNCH),
                'control_backend:=lease_source_v1', 'enable_motion:=false',
                'params_file:='+str(self.config_path),
                'dds_profile:='+str(Path(self.manifest['install_prefix'])/PROFILE)]
            with self.lock: self.spawn_attempted = True; self.state = 'SPAWNING'
            process = self.spawn(command, env=dict(self.environment), stdin=subprocess.DEVNULL,
                stdout=self.stream, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True,
                cwd=self.manifest['install_prefix'])
            # Always retain a late return BEFORE checking cancel/context.
            with self.lock:
                self.process = process; self.spawn_returned = True; self.state = 'WAITING_READY'
            if type(getattr(process, 'pid', None)) is not int or process.pid <= 1:
                raise AuthorityError('NAVIGATION_PROCESS_INVALID')
            while not self._observe(preparing=True): self.cancel_event.wait(.02)
            self._zero(); self._check(preparing=True)
            with self.lock:
                if self.cancel_event.is_set(): raise AuthorityError('NAVIGATION_SESSION_CANCELLED')
                self.state = 'PREPARED'
        except BaseException as exc:
            with self.lock: self.state = 'FAULT'; self.reason = getattr(exc,'code','NAVIGATION_PREPARATION_FAILED')
            raise
        finally:
            with self.lock: self.working = False
        return self.snapshot()

    def verify_current(self):
        with self.lock:
            if self.working or self.state != 'PREPARED':
                raise AuthorityError('NAVIGATION_SESSION_NOT_PREPARED')
            self.working = True
        try:
            if not self._observe(preparing=False): raise AuthorityError('NAVIGATION_OBSERVATION_UNAVAILABLE')
        except BaseException as exc:
            with self.lock: self.state = 'FAULT'; self.reason = getattr(exc,'code','NAVIGATION_OBSERVATION_FAILED')
            raise
        finally:
            with self.lock: self.working = False
        return self.snapshot()

    def cancel(self):
        self.cancel_event.set()  # Does not wait for a probe/spawn or claim stop.

    def close(self):
        self.cancel()
        with self.lock:
            if self.working: raise AuthorityError('NAVIGATION_OPERATION_STILL_WORKING')
            if self.state == 'CLOSED': return copy.deepcopy(self.cleanup)
            if self.spawn_attempted and (not self.spawn_returned or type(getattr(self.process,'pid',None)) is not int
                                         or self.process.pid <= 1):
                raise AuthorityError('NAVIGATION_SPAWN_UNCERTAIN')
            self.working = True; self.state = 'CLEANING'
        try:
            self._zero()  # Required even after source/context failure; no context revival.
            value = self.finish(self.process)
            if isinstance(value, dict):
                value = dict(value, scope='registered_navigation_launch_group_only')
                with self.lock: self.cleanup = copy.deepcopy(value)
            if (not isinstance(value, dict) or value.get('created') is not (self.process is not None)
                    or value.get('cleanup_verified') is not True
                    or self.process is not None and (value.get('leader_exited') is not True
                                                     or value.get('process_group_gone') is not True)):
                raise AuthorityError('NAVIGATION_CLEANUP_UNCONFIRMED')
            if self.stream is not None: self.stream.close(); self.stream = None
            with self.lock: self.state = 'CLOSED'
            return copy.deepcopy(value)
        except BaseException as exc:
            with self.lock: self.state = 'FAULT'; self.reason = self.reason or getattr(exc,'code','NAVIGATION_CLEANUP_FAILED')
            raise
        finally:
            with self.lock: self.working = False

    def snapshot(self):
        # No poll/reaping in display reads, particularly during owned cleanup.
        with self.lock:
            age = None if self.observation is None else self.clock()-self.observation['generated_monotonic_s']
            fresh = (self.state=='PREPARED' and not self.cancel_event.is_set()
                     and age is not None and 0 <= age <= .5)
            return dict(state=self.state, reason_code=self.reason, navigation_session_id=self.session,
                mapping_session_id=self.evidence['execution_artifact']['mapping_session_id'],
                registered_process_id=getattr(self.process,'pid',None), working=self.working,
                unresolved=self.state!='CLOSED', cancellation_requested=self.cancel_event.is_set(),
                spawn_attempted=self.spawn_attempted, spawn_returned=self.spawn_returned,
                launch_attestation=copy.deepcopy(self.attestation), config_sha256=self.evidence['navigation_parameters_sha256'],
                config_path=str(self.config_path), observation=copy.deepcopy(self.observation),
                cleanup=copy.deepcopy(self.cleanup), runtime_parameters_verified=fresh,
                observation_age_s=age, observation_scope='cooperative_ROS_graph_and_explicit_parameters_only',
                publisher_pid_binding_verified=False,
                final_output_owned=False, motion_authorized=False)
