"""Exercise the real search callbacks without ROS, network or robot motion.

The functions are extracted from the executable rather than rewritten here;
their I/O dependencies are deterministic fakes. This checks the orchestration
between confirmation, the same action goal, stop, evidence save and return.
"""
import ast
import math
import sys
import time
from pathlib import Path
from types import SimpleNamespace as S

import pytest

CAMERA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CAMERA))
sys.path.insert(0, str(CAMERA.parent))
from two_frame_confirmation import TwoFrameConfirmer
from object_position import validate_evidence_inputs, position_error_reason
from nav_cancel_identity import cancellation_acknowledged, navigation_terminal
from skills.search_adapter import make_search_skills
from skills.visual_evidence import VisualEvidenceSkill
from skills.search_mission import SearchMission
from framework.localization_session import LocalizationSessionError


class UseGlobals(ast.NodeTransformer):
    def visit_Nonlocal(self, node):
        return ast.copy_location(ast.Global(names=node.names), node)


def extracted(*names):
    source = ast.parse((CAMERA / 'run_object_search.py').read_text())
    main = next(node for node in source.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
    selected = [node for node in main.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in selected} == set(names)
    return compile(ast.fix_missing_locations(UseGlobals().visit(ast.Module(body=selected, type_ignores=[]))),
                   'run_object_search.py', 'exec')


def task_body():
    source = ast.parse((CAMERA / 'run_object_search.py').read_text())
    main = next(node for node in source.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
    bindings = [node for block in main.body if isinstance(block, ast.Try)
                for node in block.body if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'mission' for t in node.targets)]
    assert len(bindings) == 1
    # Use the actual production binding and wrapper, excluding device enable.
    call=ast.Expr(value=ast.Call(func=ast.Name(id='run_mission',ctx=ast.Load()),args=[],keywords=[]))
    return compile(ast.fix_missing_locations(ast.Module(body=bindings+[call],type_ignores=[])),
                   'run_object_search.py', 'exec')


def production_skill_binding():
    source = ast.parse((CAMERA / 'run_object_search.py').read_text())
    main = next(node for node in source.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
    bindings = [node for block in main.body if isinstance(block, ast.Try)
                for node in block.body if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'skills' for t in node.targets)]
    assert len(bindings) == 1
    return compile(ast.fix_missing_locations(ast.Module(body=bindings, type_ignores=[])),
                   'run_object_search.py', 'exec')


class Failure(Exception):
    def __init__(self, *args):
        self.detail = args
        super().__init__(*args)


class Future:
    def __init__(self, value=None, ready=True):
        self.value = value
        self.ready = ready

    def done(self):
        return self.ready

    def result(self):
        assert self.ready
        return self.value


def message(stamp, box):
    return {'status': 'ok', 'stamp_ns': stamp, 'image_width': 640, 'image_height': 480,
            'frame_id': 'optical', 'objects': [{'label': 'bottle', 'confidence': .5,
                                                 'depth_z_m': None, 'box_xyxy': box}]}


class Harness:
    def __init__(self, cancel='accepted', terminal_status=5, save_fails=False, stop_fails=False):
        self.events = []
        self.cancel = cancel
        self.save_fails = save_fails
        self.stop_fails = stop_fails
        self.result = Future(S(status=terminal_status), ready=False)
        self.goal_id = S(uuid=list(range(16)))
        self.goal_handle = S(accepted=True, goal_id=self.goal_id, get_result_async=lambda: self.result,
                             cancel_goal_async=lambda: Future('cancel'))
        self.ns = {}
        self.tick = 0
        self.confirmer = TwoFrameConfirmer('bottle')
        self.confirmer.reset('test-task', 100_000_000_000)
        self.frames = [message(100_000_000_001, [0, 10, 20, 30]),
                       message(100_100_000_001, [610, 10, 639, 30])]
        self.frame = S(stamp_ns=self.frames[-1]['stamp_ns'], frame_id='optical', width=640, height=480)
        self.cache = S(get_pinned=lambda stamps: self.frame if self.frame.stamp_ns in stamps else None,
                       release=lambda: self.events.append(('release',)))
        self.node = S(record=lambda name, payload: self.events.append((name, payload)),
                      get_clock=lambda: S(now=lambda: S(nanoseconds=100_200_000_001, to_msg=lambda: None)),
                      set_enabled=lambda enabled: self.events.append(('enabled', enabled)))
        self.nav = S(send_goal_async=self.send_goal)
        self.ns.update({
            'NavigateToPose': S(Goal=lambda: S(pose=S(header=S(frame_id=None, stamp=None),
                pose=S(position=S(x=0, y=0), orientation=S(z=0, w=0))))),
            'math': math, 'time': time, 'Path': Path, 'TaskError': Failure,
            'SearchMission':SearchMission,'confirmer':self.confirmer,'initial_map_hash':'map-digest','initial_map_bundle':{'digest':'bundle-digest'},
            'guard': lambda: None, 'check_localization_session':lambda **kw:None, 'stage': lambda *args: self.events.append(('stage',) + args),
            'verify_return_map_identity': lambda: self.events.append(('return_map_checked',)),
            'n': self.node, 'nav': self.nav, 'wait': self.wait, 'spin': self.spin,
            'cancellation_acknowledged': cancellation_acknowledged, 'navigation_terminal': navigation_terminal,
            'stopped': self.stopped, 'pose': lambda: [0., 0., 0.], 'phase': 'search',
            'handle': None, 'pending_goal_future': None, 'submission_uncertain': False,
            'candidate_pause_until': 0., 'navigation_failure': None, 'visual_mode': True,
            'confirmation': [None], 'label': '瓶子', 'a': S(target='bottle', operation='search',
                max_seconds=600., max_stations=2),
            'search_policy': {'capture': {'station_observe_s': .1}, 'capture_timeout_s': 3,
                              'return_reserve_s': 170},
            'observations': [], 'ledger': S(add=lambda *x: None,seen=lambda pose:False), 'child': None, 'photo': None,
            'capture_warning': None, 'target_confirmed': None, 'camera_info': [],
            'evidence_cache': self.cache, 'EvidenceWriteJob': self.make_job,
            'validate_evidence_inputs': validate_evidence_inputs, 'position_error_reason': position_error_reason,
        })
        exec(extracted('go', 'inspect', 'check_photo_navigation_idle', 'attach_photo_job',
                       'photo_position', 'observe_and_save','mission_phase','pause_after_return',
                       'run_mission'), self.ns)
        self.photo_skill = VisualEvidenceSkill(
            task_id='test-task', target='bottle', cache=self.cache,
            check_navigation_idle=self.ns['check_photo_navigation_idle'],
            stop_and_verify=self.stopped, guard=lambda: self.ns['guard'](),
            spin=lambda seconds: self.ns['spin'](seconds), position=self.ns['photo_position'],
            make_job=lambda evidence, frame, mapped, reason: self.ns['EvidenceWriteJob'](
                Path('/tmp'), evidence, frame, map_target_position=mapped,
                position_unavailable_reason=reason),
            attach_job=self.ns['attach_photo_job'],
            terminate_job=lambda job: self.ns['terminate_capture'](job), record=self.node.record,
            timeout_error=lambda: self.ns['capture_error']('CAPTURE_TIMEOUT','Evidence write timed out'))
        self.ns['skills'] = make_search_skills(self.ns['go'], self.ns['inspect'], 'delegate',
                                                stop_and_verify=self.stopped, save_visual_evidence=self.photo_skill.run)

    def send_goal(self, goal):
        self.events.append(('goal', goal))
        return Future(self.goal_handle)

    def wait(self, future, timeout):
        if future.value == 'cancel':
            self.events.append(('cancel_response', self.cancel))
            if self.cancel in ('accepted', 'already_terminal'):
                self.result.ready = True
            selected = self.goal_id if self.cancel == 'accepted' else S(uuid=list(range(1,17)))
            return S(return_code=0 if self.cancel in ('accepted','mismatch') else 1,
                     goals_canceling=[S(goal_id=selected)] if self.cancel in ('accepted','mismatch') else [])
        return future.result()

    def spin(self, _):
        if self.tick < len(self.frames):
            item = self.frames[self.tick]
            evidence = self.confirmer.update(item, item['stamp_ns'])
            self.tick += 1
            if evidence is not None:
                self.ns['confirmation'][0] = evidence
                self.events.append(('confirmed',))

    def stopped(self):
        self.events.append(('stopped',))
        if self.stop_fails:
            raise RuntimeError('stop not verified')

    def save(self, output, confirmation, frame, **kwargs):
        self.events.append(('save', confirmation.second_stamp_ns, frame.stamp_ns))
        if self.save_fails:
            raise OSError('disk full')
        return {'saved': '/tmp/confirmed-photo', 'source_stamp_ns': frame.stamp_ns,
                'position_status': 'unavailable', 'depth_available': False}

    def make_job(self, output, confirmation, frame, **kwargs):
        return S(process=None, start=lambda: None, done=lambda: True,
                 result=lambda: self.save(output, confirmation, frame, **kwargs),
                 enforce_timeout=lambda: None,ensure_cleanup=lambda:None)


def test_wrong_goal_cancellation_does_not_advance_to_capture():
    h = Harness(cancel='mismatch')
    with pytest.raises(Failure) as raised:
        h.ns['go']([1., 0., 0.], watch_candidates=True)
    assert 'CANCEL_REJECTED' in raised.value.detail
    assert not any(event[0] in ('stopped','save') for event in h.events)


def test_localization_session_change_blocks_goal_before_submission():
    h=Harness()
    def changed(**kwargs):
        assert kwargs=={'force':True}
        raise LocalizationSessionError('publisher replaced')
    h.ns.update(localization_session=S(check=changed),
                LocalizationSessionError=LocalizationSessionError)
    exec(extracted('check_localization_session'),h.ns)
    with pytest.raises(Failure) as raised:h.ns['go']([1.,0.,0.],watch_candidates=True)
    assert 'LOCALIZATION_SESSION_INVALID' in raised.value.detail
    assert not any(event[0]=='goal' for event in h.events)


def event_index(events, name):
    return next(i for i, event in enumerate(events) if event[0] == name)


def test_two_distinct_frames_cancel_same_goal_stop_then_save_without_centering():
    h = Harness()
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    assert h.tick == 2
    assert h.ns['observe_and_save']() is True
    names = [e[0] for e in h.events]
    assert names.count('goal') == 1  # no centering goal
    assert event_index(h.events, 'confirmed') < event_index(h.events, 'navigation_cancel_requested')
    assert event_index(h.events, 'navigation_terminal_confirmed') < event_index(h.events, 'stopped')
    assert event_index(h.events, 'stopped') < event_index(h.events, 'save')
    save = next(e for e in h.events if e[0] == 'save')
    assert save[1] == save[2] == h.frames[-1]['stamp_ns']
    assert h.ns['target_confirmed'] is True
    assert h.ns['photo']['capture_mode'] == 'visual_evidence'
    assert h.tick == 2  # no second confirmation after stopping


def test_observation_returns_locked_confirmation_without_writing_a_photo():
    h=Harness()
    evidence=h.ns['skills'].observe_target()
    assert evidence is h.ns['confirmation'][0]
    assert evidence.first_stamp_ns != evidence.second_stamp_ns
    assert h.ns['photo'] is None
    assert not any(event[0] in ('save','release') for event in h.events)


@pytest.mark.parametrize('field', ['handle','pending_goal_future','submission_uncertain'])
def test_save_refuses_unresolved_navigation_even_with_two_frames(field):
    h=Harness()
    assert h.ns['go']([1.,0.,0.],watch_candidates=True) is False
    h.ns[field]=True
    with pytest.raises(RuntimeError,match='navigation terminal'):
        h.ns['observe_and_save']()
    assert h.ns['photo'] is None
    assert not any(event[0]=='save' for event in h.events)


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_both_adapters_use_same_two_frame_photo_skill(mode):
    h=Harness()
    h.ns['skills']=make_search_skills(h.ns['go'],h.ns['inspect'],mode,
                                    stop_and_verify=h.stopped,
                                    save_visual_evidence=h.photo_skill.run)
    assert h.ns['go']([1.,0.,0.],watch_candidates=True) is False
    assert h.ns['observe_and_save']() is True
    assert h.ns['photo']['source_stamp_ns']==h.frames[-1]['stamp_ns']
    assert len([event for event in h.events if event[0]=='goal'])==1


@pytest.mark.parametrize('terminal_status', [4, 5])
def test_rejected_cancel_accepts_only_same_goal_terminal_result(terminal_status):
    h = Harness(cancel='already_terminal', terminal_status=terminal_status)
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    assert any(e[0] == 'stopped' for e in h.events)


@pytest.mark.parametrize('cancel,status,reason', [
    ('rejected', 5, 'CANCEL_REJECTED'),
    ('already_terminal', 6, 'UNEXPECTED_TERMINAL_STATUS'),
])
def test_unconfirmed_or_failed_cancel_does_not_proceed_to_capture(cancel, status, reason):
    h = Harness(cancel=cancel, terminal_status=status)
    with pytest.raises(Failure) as raised:
        h.ns['go']([1., 0., 0.], watch_candidates=True)
    assert reason in raised.value.detail
    assert not any(e[0] == 'save' for e in h.events)


def test_stop_failure_prevents_capture_and_return():
    h = Harness(stop_fails=True)
    with pytest.raises(RuntimeError, match='stop not verified'):
        h.ns['go']([1., 0., 0.], watch_candidates=True)
    assert not any(e[0] == 'save' for e in h.events)


def test_missing_both_evidence_images_is_capture_failure():
    h = Harness()
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    h.ns['evidence_cache'] = S(get_pinned=lambda stamps: None,
                               release=lambda: h.events.append(('release',)))
    h.photo_skill.cache = h.ns['evidence_cache']
    assert h.ns['observe_and_save']() is True
    assert h.ns['target_confirmed'] is True
    assert h.ns['photo'] is None
    assert 'EVIDENCE_IMAGE_MISSING' in h.ns['capture_warning']
    assert not any(e[0] == 'save' for e in h.events)


def test_safety_failure_during_photo_encoding_propagates_to_outer_cleanup():
    h = Harness()
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    h.ns['EvidenceWriteJob'] = lambda *args, **kwargs: S(
        process=S(pid=10), start=lambda: None, done=lambda: False,
        enforce_timeout=lambda: None)
    def broken_spin(_):
        raise Failure('SAFETY_GATE', 'SCAN_STALE')
    h.ns['spin'] = broken_spin
    with pytest.raises(Failure, match='SCAN_STALE'):
        h.ns['observe_and_save']()
    assert h.ns['child'].process.pid == 10  # cleanup retains the job's sole reaper
    assert not any(e[0] == 'return' for e in h.events)
    assert ('release',) in h.events


def test_photo_timeout_with_stuck_worker_io_propagates_to_outer_cleanup():
    h = Harness()
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    h.ns['EvidenceWriteJob'] = lambda *args, **kwargs: S(
        process=S(pid=10), start=lambda: None, done=lambda: False,
        enforce_timeout=lambda: True)
    h.ns['capture_error'] = lambda *args: Failure(*args)
    with pytest.raises(Failure, match='CAPTURE_TIMEOUT'):
        h.ns['observe_and_save']()
    assert h.ns['child'].process.pid == 10
    assert h.ns['photo'] is None
    assert not any(e[0] in ('save', 'return') for e in h.events)
    assert ('release',) in h.events


def test_done_writer_with_unconfirmed_cleanup_cannot_return_to_departure():
    h=Harness()
    assert h.ns['go']([1.,0.,0.],watch_candidates=True) is False
    def unresolved():raise RuntimeError('writer cleanup unconfirmed')
    job=S(process=S(pid=10),start=lambda:None,done=lambda:True,
          ensure_cleanup=unresolved,result=lambda:pytest.fail('must not claim photo'))
    h.ns['EvidenceWriteJob']=lambda *args,**kwargs:job
    with pytest.raises(RuntimeError,match='cleanup unconfirmed'):h.ns['observe_and_save']()
    assert h.ns['child'] is job
    assert h.ns['photo'] is None
    assert not any(e[0]=='return' for e in h.events)
    assert ('release',) in h.events


def test_photo_failure_keeps_detection_and_executes_normal_return_path():
    h = Harness(save_fails=True)
    assert h.ns['go']([1., 0., 0.], watch_candidates=True) is False
    h.ns.update({
        'skills': make_search_skills(lambda home: h.events.append(('return', home)),
                                     h.ns['inspect'], 'delegate', stop_and_verify=h.stopped,
                                     verify_return=lambda target: h.events.append(('verified_home',target)),
                                     save_visual_evidence=h.photo_skill.run),
        'plan': {'stations': [{'x_m': 1, 'y_m': 0, 'view_yaws_rad': [0]}]},
        'begin': time.monotonic(), 'home': [0., 0., 0.],
        'require_at_home': lambda pose, home: None,
    })
    exec(task_body(), h.ns)
    assert h.ns['target_confirmed'] is True
    assert h.ns['photo'] is None
    assert 'disk full' in h.ns['capture_warning']
    assert event_index(h.events, 'photo_save_failed') < event_index(h.events, 'return')
    assert event_index(h.events, 'return_map_checked') < event_index(h.events, 'return')
    assert event_index(h.events, 'return') < event_index(h.events, 'verified_home') < event_index(h.events, 'return_completed')
    assert h.ns['returned'] is True
    assert len([e for e in h.events if e[0] == 'goal']) == 1


def test_home_verification_failure_does_not_report_return_or_disable_early():
    h = Harness()
    def verify(_):
        h.events.append(('verify_failed',))
        raise RuntimeError('pose stale')
    h.ns.update({
        'skills': make_search_skills(lambda home: h.events.append(('return', home)),
                                     lambda: True, 'delegate', stop_and_verify=h.stopped,
                                     verify_return=verify),
        'plan': {'stations': []}, 'begin': time.monotonic(), 'home': [0., 0., 0.],
        'returned': False, 'a': S(operation='return_home',max_seconds=600.,max_stations=2),
    })
    with pytest.raises(RuntimeError,match='pose stale'):
        exec(task_body(),h.ns)
    assert h.ns['returned'] is False
    assert [event[0] for event in h.events]==['search_phase_finished','return_map_checked','return_started','return','verify_failed']


def test_failed_return_map_check_never_sends_return_goal():
    h = Harness()
    def reject():
        raise Failure('LOCALIZATION_OR_MAP', 'RETURN_MAP_IDENTITY_UNCONFIRMED')
    h.ns.update({'skills': make_search_skills(lambda home: h.events.append(('return', home)),
                  lambda: True, 'delegate', stop_and_verify=h.stopped),
                 'plan': {'stations': []}, 'begin': time.monotonic(), 'home': [0.,0.,0.],
                 'returned': False, 'a': S(operation='return_home',max_seconds=600.,max_stations=2), 'verify_return_map_identity': reject})
    with pytest.raises(Failure, match='RETURN_MAP_IDENTITY_UNCONFIRMED'):
        exec(task_body(), h.ns)
    assert not any(e[0] in ('return_started','return','return_completed') for e in h.events)
    assert h.ns['returned'] is False


@pytest.mark.parametrize('mode', ['delegate','legacy'])
def test_production_binding_uses_live_pose_to_verify_requested_departure(mode):
    events=[]
    departure=[2.,3.,.5]
    live_pose=[2.01,3.,.49]
    ns={'make_search_skills':make_search_skills,
        'go':lambda target: events.append(('navigate',target)),
        'inspect':lambda:None, 'adapter_mode':mode, 'effective_policy':None,
        'photo_skill':S(run=lambda evidence:None),
        'stopped':lambda:None,
        'pose':lambda: events.append(('live_pose',)) or live_pose,
        'require_at_home':lambda pose,target: events.append(('verify',pose,target))}
    exec(production_skill_binding(),ns)
    ns['skills'].return_to_departure(departure)
    assert events == [('navigate',departure),('live_pose',),('verify',live_pose,departure)]


def test_visual_stream_staleness_blocks_search_but_not_confirmed_return():
    cleared = []
    ns = {'last_stage': [None], 'last_status_write': [0], 'active': True,
          'n': S(rows={'/exploration/state': [{'receive_wall_s': 100.}]},
                 state={'enabled': True, 'ready_error': None}),
          'time': S(monotonic=lambda: 100., time=lambda: 100.),
          'begin': 99., 'a': S(operation='search', max_seconds=600.),
          'phase': 'search', 'visual_mode': True, 'confirmation': [None],
          'camera_received': [0.], 'confirmer': S(clear_pending=cleared.append),
          'TaskError': Failure, 'stage': lambda *_: None,
          'check_localization_session':lambda **kw:None,
          'supervisor_error': lambda _: RuntimeError('supervisor stopped')}
    ns.update(handle=None,pending_goal_future=None,child=None,report_execution_health=lambda *a:None)
    exec(extracted('guard'), ns)
    with pytest.raises(Failure, match='DETECTION_STREAM_STALE'):
        ns['guard']()
    assert cleared == ['STREAM_STALE']
    ns['confirmation'][0] = object()
    ns['guard']()  # confirmation has already frozen fresh evidence
    ns['phase'] = 'return'; ns['confirmation'][0] = None
    ns['guard']()  # camera is unnecessary for laser-based return
    ns['n'].state['enabled'] = False
    with pytest.raises(RuntimeError, match='supervisor stopped'):
        ns['guard']()  # independent safety gate still applies


def test_final_cleanup_spin_does_not_report_or_reenter_arming_after_channel_closes():
    def unexpected(*a):raise AssertionError('cleanup must not send health or enforce arming')
    ns=dict(last_stage=[None],last_status_write=[0.],active=False,health_finalizing=[True],
            report_execution_health=unexpected,health_sender=object(),health_arming=[True],health_waiting=[False])
    exec(extracted('guard'),ns)
    ns['guard']()

@pytest.mark.parametrize('changed',['none','restart','missing','task','map'])
def test_actual_executor_binds_only_matching_manager_receipt(changed):
    from framework.localization_session import (LocalizationSessionGuard,
        parse_start_context,verify_start_context,make_start_context)
    maps=[S(node_name='slam_toolbox',node_namespace='/',topic_type='nav_msgs/msg/OccupancyGrid',endpoint_gid=[1]*24)]
    transforms=[S(node_name='slam_toolbox',node_namespace='/',topic_type='tf2_msgs/msg/TFMessage',endpoint_gid=[2]*24)]
    guard=LocalizationSessionGuard(lambda topic:maps if topic=='/map' else transforms)
    check={'ready':True,'loaded_map':{'prefix':'/maps/current','mode':'localization','sha256':'a'*64,'disk_bundle':{'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},
        'publisher_session':{'scope':'observed_dds_publisher_endpoints','invalidated':False,'error':None,
         'expected':{'node':'/slam_toolbox','map_gid':'01'*24,'tf_gid':'02'*24}}}}
    import json
    env={'ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED':'1',
         'ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT':json.dumps(make_start_context(check,'current-task'))}
    if changed=='restart':maps[0].endpoint_gid=[9]*24
    if changed=='missing':env.pop('ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT')
    ns=dict(localization_session=guard,os=S(environ=env),LocalizationSessionError=LocalizationSessionError,
        parse_start_context=parse_start_context,verify_start_context=verify_start_context,
        TaskError=Failure,confirmer=S(task_id='other-task' if changed=='task' else 'current-task'),
        environment={'map_prefix':'/maps/other' if changed=='map' else '/maps/current'},
        initial_map_hash='a'*64,initial_map_bundle={'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},expected_localization_context=None)
    exec(extracted('bind_localization_session'),ns)
    if changed=='none':
        ns['bind_localization_session']()
        assert ns['expected_localization_context']['task_id']=='current-task'
    else:
        with pytest.raises(Failure) as caught:ns['bind_localization_session']()
        assert caught.value.detail[:2]==('LOCALIZATION_OR_MAP','LOCALIZATION_SESSION_INVALID')
        assert ns['expected_localization_context'] is None


@pytest.mark.parametrize('field', ['handle', 'pending_goal_future', 'submission_uncertain'])
def test_actual_navigation_does_not_overwrite_unresolved_goal(field):
    h = Harness()
    prior = object() if field != 'submission_uncertain' else True
    h.ns[field] = prior
    with pytest.raises(Failure, match='NAVIGATION_GOAL_UNRESOLVED'):
        h.ns['go']([0., 0., 0.])
    assert h.ns[field] is prior
    assert not any(e[0] == 'goal' for e in h.events)


@pytest.mark.parametrize('receipt', [None, S(), S(accepted=None), S(accepted=0), S(accepted=1)])
def test_actual_navigation_keeps_invalid_acceptance_for_cleanup(receipt):
    h = Harness()
    h.goal_handle = receipt
    with pytest.raises(Failure, match='GOAL_ACCEPTANCE_INVALID'):
        h.ns['go']([0., 0., 0.])
    assert h.ns['handle'] is None
    assert h.ns['pending_goal_future'] is not None
    assert h.ns['pending_goal_future'].result() is receipt


def test_actual_explicit_goal_rejection_is_not_unresolved():
    h = Harness()
    h.goal_handle = S(accepted=False)
    with pytest.raises(Failure, match='GOAL_REJECTED'):
        h.ns['go']([0., 0., 0.])
    assert h.ns['handle'] is None and h.ns['pending_goal_future'] is None


@pytest.mark.parametrize('status', [None, 0, 1, 2, 3, 4.0, '4', True])
def test_actual_navigation_keeps_handle_on_invalid_terminal_result(status):
    h = Harness()
    h.result.ready = True
    h.result.value = S(status=status)
    with pytest.raises(Failure, match='NAVIGATION_RESULT_INVALID'):
        h.ns['go']([0., 0., 0.])
    assert h.ns['handle'] is h.goal_handle
    assert not any(e[0] == 'wheels_stopped' for e in h.events)


@pytest.mark.parametrize('status', [4, 5, 6])
def test_actual_navigation_releases_only_known_terminal_handle(status):
    h = Harness()
    h.result.ready = True
    h.result.value = S(status=status)
    if status == 4:
        h.ns['go']([0., 0., 0.])
    else:
        with pytest.raises(Failure, match='NAVIGATION_RESULT_FAILED'):
            h.ns['go']([0., 0., 0.])
    assert h.ns['handle'] is None


def test_actual_missing_submission_future_keeps_unknown_outcome():
    h = Harness()
    h.nav.send_goal_async = lambda goal: None
    with pytest.raises(Failure, match='GOAL_SUBMISSION_UNCERTAIN'):
        h.ns['go']([0., 0., 0.])
    assert h.ns['submission_uncertain'] is True
