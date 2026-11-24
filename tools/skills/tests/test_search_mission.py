"""Production mission sequencing with fake motion and injectable time."""
import sys
from pathlib import Path
from types import SimpleNamespace as S

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from skills.search_mission import SearchMission


class Harness:
    def __init__(self, *, operation='search', observations=(False, False, True), **overrides):
        self.now=100.
        self.events=[]
        self.cancelled=False
        self.locked=False
        self.observations=iter(observations)
        self.departure=[.1,.2,.3]
        self.stations=[{'x_m':1.,'y_m':2.,'view_yaws_rad':[0.,1.]},
                       {'x_m':3.,'y_m':4.,'view_yaws_rad':[2.]}]
        self.skills=S(navigate_to=self.navigate,return_to_departure=self.return_home,
                      stop_and_verify=lambda:self.events.append(('stop',)))
        args=dict(task_id='task-a',map_revision='sha-a',operation=operation,
                  stations=self.stations,departure=self.departure,max_stations=22,
                  max_seconds=60,return_reserve_s=20,skills=self.skills,
                  observe_and_save=self.observe,has_locked_target=lambda:self.locked,
                  seen=lambda pose:False,verify_return_map=lambda:self.events.append(('map',)),
                  guard=self.guard,on_phase=lambda phase:self.events.append(('phase',phase)),
                  pause_after_return=lambda:self.events.append(('pause',)),
                  record=lambda name,data:self.events.append((name,data)),clock=lambda:self.now)
        args.update(overrides)
        self.args=args
        self.mission=SearchMission(**args)

    def navigate(self,pose,**kwargs):
        self.events.append(('navigate',list(pose),kwargs))
        return True

    def observe(self):
        self.events.append(('observe',))
        return next(self.observations)

    def guard(self):
        if self.cancelled:raise RuntimeError('cancelled')

    def return_home(self,pose):
        self.events.append(('return',list(pose)))

    def run(self):
        self.mission.run(100.)

    def names(self):
        return [event[0] for event in self.events]


def test_found_sequences_observation_then_map_checked_return_and_stop():
    h=Harness();h.run()
    assert h.names()==['phase','observe','navigate','observe','navigate','observe',
                       'search_phase_finished','phase','map','return_started','return',
                       'return_completed','pause','stop']
    assert h.mission.target_found and h.mission.returned and h.mission.finished
    assert h.mission.visited==[[1.,2.,0.]]
    assert h.mission.search_end_reason=='target_confirmed'


def test_return_only_does_not_observe_or_claim_found_target():
    h=Harness(operation='return_home',observations=());h.run()
    assert 'observe' not in h.names() and 'navigate' not in h.names()
    assert h.mission.search_end_reason=='return_only'
    assert h.mission.returned and not h.mission.target_found


def test_route_exhaustion_means_only_this_route_was_tried():
    h=Harness(observations=[False]*4);h.run()
    assert h.mission.search_end_reason=='route_exhausted'
    assert h.mission.visited==[[1.,2.,0.],[1.,2.,1.],[3.,4.,2.]]
    data=next(event[1] for event in h.events if event[0]=='search_phase_finished')
    assert data=={'reason':'route_exhausted','complete_visual_coverage':False}


def test_same_mission_seen_view_is_skipped_not_counted_as_new_visit():
    h=Harness(observations=[False]*3,seen=lambda pose:pose[2]==1.)
    h.run()
    assert h.mission.visited==[[1.,2.,0.],[3.,4.,2.]]
    assert h.names().count('view_skipped')==1


def test_resume_interrupted_waypoint_only_once_without_candidate_watch():
    h=Harness(observations=(False,False,True))
    def nav(pose,**kwargs):
        h.events.append(('navigate',list(pose),kwargs))
        return not kwargs.get('watch_candidates',False)
    h.skills.navigate_to=nav
    h.run()
    navs=[event for event in h.events if event[0]=='navigate']
    assert navs==[('navigate',[1.,2.,0.],{'watch_candidates':True}),
                  ('navigate',[1.,2.,0.],{})]
    assert h.mission.target_found


def test_observation_cannot_launch_resume_after_return_budget_begins():
    h=Harness(observations=(False,False))
    def nav(pose,**kwargs):
        h.events.append(('navigate',list(pose),kwargs))
        return False
    original=h.mission.observe_and_save
    def observe():
        result=original()
        if h.names().count('observe')==2:h.now=140.
        return result
    h.skills.navigate_to=nav;h.mission.observe_and_save=observe
    h.run()
    assert h.names().count('navigate')==1
    assert h.mission.search_end_reason=='return_budget' and h.mission.returned


def test_time_budget_expiring_in_navigation_does_not_start_new_observation():
    h=Harness(observations=(False,))
    original=h.skills.navigate_to
    def nav(pose,**kwargs):
        result=original(pose,**kwargs);h.now=141.;return result
    h.skills.navigate_to=nav;h.run()
    assert h.names().count('observe')==1
    assert h.mission.returned and h.mission.search_end_reason=='return_budget'


def test_already_locked_photo_can_finish_without_new_view_after_cutoff():
    h=Harness(observations=(False,True))
    original=h.skills.navigate_to
    def nav(pose,**kwargs):
        original(pose,**kwargs);h.locked=True;h.now=141.;return False
    h.skills.navigate_to=nav;h.run()
    assert h.names().count('observe')==2 and h.names().count('navigate')==1
    assert h.mission.search_end_reason=='target_confirmed'


def test_no_time_left_at_entry_returns_without_starting_observation():
    h=Harness(observations=());h.now=140.;h.run()
    assert 'observe' not in h.names() and 'navigate' not in h.names()
    assert h.mission.returned


@pytest.mark.parametrize('where',['observe','navigate','map','return','pause','stop'])
def test_failures_propagate_to_owner_without_automatic_new_motion(where):
    h=Harness(observations=(False,True))
    def failed(*args,**kwargs):
        h.events.append(('failure',where));raise RuntimeError(where)
    if where=='observe':h.mission.observe_and_save=failed
    elif where=='navigate':h.skills.navigate_to=failed
    elif where=='map':h.mission.verify_return_map=failed
    elif where=='return':h.skills.return_to_departure=failed
    elif where=='pause':h.mission.pause_after_return=failed
    else:h.skills.stop_and_verify=failed
    with pytest.raises(RuntimeError,match=where):h.run()
    assert h.names()[-1]=='failure'
    assert h.mission.returned is (where in ('pause','stop'))
    assert not h.mission.finished
    if where in ('observe','navigate','map'):assert 'return' not in h.names()


def test_cancellation_after_observation_never_turns_into_return_command():
    h=Harness()
    def observe():h.cancelled=True;return True
    h.mission.observe_and_save=observe
    with pytest.raises(RuntimeError,match='cancelled'):h.run()
    assert 'return' not in h.names() and 'navigate' not in h.names()
    assert not h.mission.returned


def test_cancel_arriving_during_map_check_blocks_return_submission():
    h=Harness(observations=(True,))
    def check_map():h.cancelled=True
    h.mission.verify_return_map=check_map
    with pytest.raises(RuntimeError,match='cancelled'):h.run()
    assert 'return_started' not in h.names() and 'return' not in h.names()


def test_unconfirmed_resumed_waypoint_cannot_be_recorded_as_visited():
    h=Harness(observations=(False,False))
    h.skills.navigate_to=lambda *args,**kwargs:False
    with pytest.raises(RuntimeError,match='arrival unconfirmed'):h.run()
    assert not h.mission.visited and 'return' not in h.names()


def test_partial_visit_evidence_survives_navigation_failure():
    h=Harness(observations=(False,False))
    original=h.skills.navigate_to
    def nav(pose,**kwargs):
        if h.names().count('navigate'):raise RuntimeError('nav failed')
        return original(pose,**kwargs)
    h.skills.navigate_to=nav
    with pytest.raises(RuntimeError,match='nav failed'):h.run()
    assert h.mission.visited==[[1.,2.,0.]]
    copied=h.mission.visited;copied[0][0]=999
    assert h.mission.visited==[[1.,2.,0.]]


def test_input_plan_and_departure_frozen_before_any_callback():
    h=Harness(observations=[False]*4)
    h.stations[0]['x_m']=999;h.stations[0]['view_yaws_rad'].clear();h.departure[0]=999
    original=h.skills.navigate_to
    def nav(pose,**kwargs):
        result=original(pose,**kwargs);pose[0]=999;return result
    h.skills.navigate_to=nav;h.run()
    assert ('return',[.1,.2,.3]) in h.events
    assert h.mission.visited==[[1.,2.,0.],[1.,2.,1.],[3.,4.,2.]]


def test_reentry_cannot_start_another_sequence():
    h=Harness(observations=(True,));h.run();prior=list(h.events)
    with pytest.raises(RuntimeError,match='already consumed'):h.run()
    assert h.events==prior


@pytest.mark.parametrize('changes',[
    {'departure':[0,0,float('nan')]}, {'max_stations':True},
    {'max_seconds':float('inf')}, {'return_reserve_s':0},
    {'return_reserve_s':60}, {'operation':'free_move'}, {'task_id':''},
    {'stations':[{'x_m':1,'y_m':2,'view_yaws_rad':[True]}]},
])
def test_invalid_plan_fails_before_callbacks(changes):
    with pytest.raises(ValueError):Harness(**changes)


@pytest.mark.parametrize('bad',[None,'true',1,{}])
def test_ambiguous_observation_result_cannot_authorize_return(bad):
    h=Harness(observe_and_save=lambda:bad)
    with pytest.raises(RuntimeError,match='observation outcome'):h.run()
    assert 'return' not in h.names()
