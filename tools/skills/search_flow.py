"""Isolated reference state machine for injected skill handlers.

This candidate is not registered with the production task manager, does not
create ROS clients or publishers, and grants no motion authority. Handlers must
be trusted adapters bound to the same task context and the existing safety
supervisor. Unit tests use fake handlers only.
"""
import math
import threading
import time
import uuid
from dataclasses import dataclass

from framework.schema_v1 import validate_observation
from framework.policy import effective_search_policy, target_name
from skills.async_runner import SkillRunner


@dataclass(frozen=True)
class SearchContext:
    task_id: str
    map_revision: str
    target: str
    departure_pose: tuple
    observation_pose: tuple
    bounds: tuple  # map x-min, x-max, y-min, y-max
    deadline: float  # local monotonic time; never persist across boots

    def __post_init__(self):
        for name in ('task_id','map_revision','target'):
            if not isinstance(getattr(self,name),str) or not getattr(self,name):raise ValueError(name+' invalid')
        target_name(self.target)
        for name in ('departure_pose','observation_pose'):
            pose=getattr(self,name)
            if not isinstance(pose,tuple) or len(pose)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in pose):
                raise ValueError(name+' invalid')
        if (not isinstance(self.bounds,tuple) or len(self.bounds)!=4
                or any(type(x) not in (int,float) or not math.isfinite(x) for x in self.bounds)):
            raise ValueError('bounds invalid')
        x0,x1,y0,y1=self.bounds
        if x0>=x1 or y0>=y1:raise ValueError('bounds invalid')
        for pose in (self.departure_pose,self.observation_pose):
            if not (x0<=pose[0]<=x1 and y0<=pose[1]<=y1):raise ValueError('pose outside bounds')
        if type(self.deadline) not in (int,float) or not math.isfinite(self.deadline):raise ValueError('deadline invalid')


class FlowFailure(Exception):
    pass


def _verified_stopped(result, started_at, now):
    evidence=result.get('evidence') or {}
    age=evidence.get('feedback_age_s')
    feedback_stamp=evidence.get('feedback_received_monotonic_s')
    gate_stamp=evidence.get('gate_received_monotonic_s')
    return (result.get('stopped_verified') is True and evidence.get('all_wheels_zero') is True
            and evidence.get('gate_stopped') is True and type(age) in (int,float)
            and math.isfinite(age) and 0<=age<=1.0
            and all(type(stamp) in (int,float) and math.isfinite(stamp)
                    and started_at<=stamp<=now and now-stamp<=1.0 for stamp in (feedback_stamp,gate_stamp)))


def _fresh_observation(result, context, now_monotonic, now_ns):
    evidence=result.get('evidence') or {}
    observation=evidence.get('observation')
    validate_observation(observation)
    if (observation['task_id']!=context.task_id or observation['map_revision']!=context.map_revision
            or observation['target']!=context.target):raise FlowFailure('OBSERVATION_IDENTITY_MISMATCH')
    received_age=now_monotonic-observation['received_monotonic_s']
    source_age=now_ns-observation['source_stamp_ns']
    if not 0<=received_age<=1.0 or not 0<=source_age<=1_000_000_000:raise FlowFailure('OBSERVATION_STALE')
    return observation


def run_search(context, handlers, cancel, *, clock=time.monotonic, wall_ns=time.time_ns,
               poll_s=.01, cleanup_s=10., policy=None):
    """Run one bounded fake/injected search; no automatic retry or motion path.

    Handler cancellation is cooperative: if it hangs, this function remains in
    cancellation and never claims a stop. Cleanup gets its own bounded request
    deadline, but cannot forcibly terminate an uncooperative handler.
    """
    if not isinstance(context,SearchContext):raise TypeError('SearchContext required')
    if not isinstance(cancel,threading.Event):raise TypeError('cancel event required')
    if context.deadline<=clock():raise ValueError('task deadline expired')
    effective_policy=effective_search_policy(policy)
    # The injected legacy observation/photo adapters do not prove the current
    # two-frame evidence contract. Do not start even a fake navigation flow
    # under that policy until the session-bound evidence chain is integrated.
    if effective_policy.mode!='strict':raise ValueError('legacy search flow requires strict recognition policy')
    runner=SkillRunner(handlers,clock=clock)
    trace=[];started={}
    def step(name,params,*,cleanup=False):
        if not cleanup and cancel.is_set():raise FlowFailure('CANCEL_REQUESTED')
        if not cleanup and clock()>=context.deadline:raise FlowFailure('TASK_DEADLINE_EXPIRED')
        invocation=uuid.uuid4().hex
        request={'schema_version':1,'task_id':context.task_id,'skill_id':name,
                 'invocation_id':invocation,'map_revision':context.map_revision,
                 'deadline':clock()+cleanup_s if cleanup else context.deadline,
                 'typed_parameters':params}
        started[invocation]=clock()
        runner.start(request)
        while True:
            state=runner.poll(invocation)
            if state['state']=='finished':break
            if not cleanup and (cancel.is_set() or clock()>=context.deadline):runner.cancel(invocation)
            time.sleep(poll_s)
        result=state['result'];trace.append(result)
        if not cleanup and cancel.is_set():raise FlowFailure('CANCEL_REQUESTED')
        if not cleanup and clock()>=context.deadline:raise FlowFailure('TASK_DEADLINE_EXPIRED')
        if result['outcome']!='succeeded':raise FlowFailure(name.upper()+'_'+result['outcome'].upper()+':'+result['code'])
        return result

    reason=None;returned=False;photo_validated=False
    try:
        ready=step('check_readiness',{'task_type':'find_object'})
        if ready['evidence'].get('ready') is not True:raise FlowFailure('READINESS_UNCONFIRMED')
        nav=step('navigate_to',{'frame_id':'map','pose':list(context.observation_pose)})
        if (nav['evidence'].get('terminal_state')!='SUCCEEDED' or nav['evidence'].get('pose_achieved') is not True
                or nav['evidence'].get('map_revision')!=context.map_revision or not _verified_stopped(nav,started[nav['invocation_id']],clock())):
            raise FlowFailure('NAVIGATION_OR_STOP_UNCONFIRMED')
        view=step('observe_target',{'target':context.target,'max_seconds':min(5.,max(.1,context.deadline-clock()))})
        obs=_fresh_observation(view,context,clock(),wall_ns())
        if view['evidence'].get('decision')=='center':
            if not effective_policy.require_centering:raise FlowFailure('CENTERING_DISABLED_BY_POLICY')
            obs=_fresh_observation(view,context,clock(),wall_ns())
            centered=step('center_target',{'observation_id':obs['observation_id']})
            if not _verified_stopped(centered,started[centered['invocation_id']],clock()):raise FlowFailure('CENTER_STOP_UNCONFIRMED')
            prior_id,prior_stamp=obs['observation_id'],obs['source_stamp_ns']
            view=step('observe_target',{'target':context.target,'max_seconds':min(5.,max(.1,context.deadline-clock()))})
            obs=_fresh_observation(view,context,clock(),wall_ns())
            if obs['observation_id']==prior_id or obs['source_stamp_ns']<=prior_stamp:raise FlowFailure('OBSERVATION_NOT_NEW')
        if view['evidence'].get('decision')!='capture' or view['evidence'].get('confirmed') is not True:
            raise FlowFailure('TARGET_NOT_CONFIRMED')
        obs=_fresh_observation(view,context,clock(),wall_ns())
        capture=step('capture_evidence',{'observation_id':obs['observation_id']})
        if capture['evidence'].get('observation_id')!=obs['observation_id'] or capture['evidence'].get('photo_validated') is not True:
            raise FlowFailure('PHOTO_UNCONFIRMED')
        photo_validated=True
        back=step('return_to_departure',{})
        if (back.get('returned') is not True or back['evidence'].get('departure_pose_confirmed') is not True
                or back['evidence'].get('map_revision')!=context.map_revision or not _verified_stopped(back,started[back['invocation_id']],clock())):
            raise FlowFailure('RETURN_OR_STOP_UNCONFIRMED')
        returned=True
    except (FlowFailure,ValueError,KeyError,TypeError) as exc:
        reason=str(exc) or type(exc).__name__
    try:
        stop=step('stop_and_verify',{},cleanup=True)
        stopped=True if _verified_stopped(stop,started[stop['invocation_id']],clock()) else None
    except (FlowFailure,ValueError,KeyError,TypeError):
        stopped=None
    if reason is None and cancel.is_set():reason='CANCEL_REQUESTED'
    if reason is None and stopped is not True:reason='STOP_UNVERIFIED'
    # No status elevates missing wheel/gate evidence into a successful stop.
    outcome='succeeded' if reason is None and returned and photo_validated and stopped is True else 'cancelled' if reason=='CANCEL_REQUESTED' and stopped is True else 'failed'
    return {'task_id':context.task_id,'map_revision':context.map_revision,'outcome':outcome,
            'reason':reason,'photo_validated':photo_validated,'returned':returned,
            'stopped_verified':stopped,'trace':trace}
