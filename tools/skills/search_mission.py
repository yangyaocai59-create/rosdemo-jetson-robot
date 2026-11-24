"""Synchronous production search/return sequence with injected existing skills.

This module owns no ROS endpoint or motion authority. The executor remains the
only owner of its navigation goal and performs final safety cleanup even when
this sequence raises. Search exhaustion is never a claim of complete coverage.
"""
import math
import threading
import time


def _pose(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 3 or
            any(type(x) not in (int, float) or not math.isfinite(x) for x in value)):
        raise ValueError('invalid mission pose')
    return tuple(float(x) for x in value)


class SearchMission:
    """One invocation, frozen route and departure, no automatic failure retry.

    The task/map labels identify this local sequence, not an authorization or
    proof of the live localization session. Trusted callbacks supply that
    evidence. A cancelled/failed callback propagates immediately to the owning
    executor, which cancels its goal and verifies wheel/gate stopping.
    """
    def __init__(self, *, task_id, map_revision, operation, stations, departure,
                 max_stations, max_seconds, return_reserve_s, skills,
                 observe_and_save, has_locked_target, seen, verify_return_map, guard, on_phase,
                 pause_after_return, record, clock=time.monotonic):
        if not all(isinstance(x, str) and x.strip() for x in (task_id, map_revision)):
            raise ValueError('mission task/map identity required')
        if operation not in ('search', 'resume_search', 'return_home'):
            raise ValueError('invalid mission operation')
        if type(max_stations) is not int or not 1 <= max_stations <= 22:
            raise ValueError('invalid station limit')
        if (any(type(x) not in (int, float) or not math.isfinite(x)
                for x in (max_seconds, return_reserve_s)) or
                not 0 < return_reserve_s < max_seconds):
            raise ValueError('invalid mission time budget')
        if not isinstance(stations, (list, tuple)):
            raise ValueError('invalid mission stations')
        route = []
        for station in stations[:max_stations]:
            if not isinstance(station, dict) or not isinstance(station.get('view_yaws_rad'), (list, tuple)):
                raise ValueError('invalid station views')
            route.extend(_pose((station.get('x_m'), station.get('y_m'), yaw))
                         for yaw in station['view_yaws_rad'])
        self.task_id, self.map_revision, self.operation = task_id, map_revision, operation
        self._departure, self._route = _pose(departure), tuple(route)
        self._search_seconds = max_seconds - return_reserve_s
        self.skills, self.observe_and_save, self.seen = skills, observe_and_save, seen
        self.has_locked_target = has_locked_target
        self.verify_return_map, self.guard, self.on_phase = verify_return_map, guard, on_phase
        self.pause_after_return, self.record, self.clock = pause_after_return, record, clock
        self._lock = threading.Lock()
        self._attempted = False
        self._visited = []
        self.returned = False
        self.finished = False
        self.target_found = False
        self.search_end_reason = None
        self.phase = 'prepared'

    @property
    def visited(self):
        return [list(pose) for pose in self._visited]

    def _phase(self, phase):
        self.phase = phase
        self.on_phase(phase)

    def run(self, started_at):
        with self._lock:
            if self._attempted:
                raise RuntimeError('mission invocation already consumed')
            self._attempted = True
        if (type(started_at) not in (int, float) or not math.isfinite(started_at)
                or started_at > self.clock()):
            raise ValueError('invalid mission start time')
        search_deadline = started_at + self._search_seconds

        def budget_left():
            return self.clock() < search_deadline

        def observe():
            self.guard()
            found = self.observe_and_save()
            if type(found) is not bool:
                raise RuntimeError('observation outcome is not a boolean')
            self.target_found = found
            return found

        def can_observe():
            # Finishing an already locked photo does not request a new view.
            # The existing executor hard deadline and writer timeout still run.
            return budget_left() or self.has_locked_target() is True

        self._phase('search')
        if self.operation == 'return_home':
            self.search_end_reason = 'return_only'
        else:
            if can_observe():
                observe()
            for view in self._route:
                if self.target_found or not budget_left():
                    break
                self.guard()
                if self.seen(list(view)):
                    self.record('view_skipped', {'pose': list(view), 'reason': 'observed_this_mission'})
                    continue
                if not budget_left():
                    break
                # Every callback gets a copy, so it cannot mutate the frozen
                # route/departure used by subsequent calls.
                arrived = self.skills.navigate_to(list(view), watch_candidates=True)
                if type(arrived) is not bool:
                    raise RuntimeError('navigation arrival outcome is not a boolean')
                if not can_observe():
                    break
                if observe():
                    break
                # Keep the original single resumption rule for a candidate
                # that did not confirm; do not consume the reserved return
                # budget by launching another waypoint after observation.
                if not arrived:
                    if not budget_left():
                        break
                    self.guard()
                    resumed = self.skills.navigate_to(list(view))
                    if resumed is not True:
                        raise RuntimeError('resumed waypoint arrival unconfirmed')
                    if not can_observe():
                        break
                    if observe():
                        break
                self._visited.append(view)
            self.search_end_reason = ('target_confirmed' if self.target_found else
                                      'return_budget' if not budget_left() else 'route_exhausted')
        self.record('search_phase_finished', {'reason': self.search_end_reason,
                                             'complete_visual_coverage': False})
        self._phase('return')
        self.guard()
        self.verify_return_map()
        self.guard()
        self.record('return_started', {})
        self.skills.return_to_departure(list(self._departure))
        # This callback includes existing navigation and live departure checks.
        # It does NOT replace the separate final cleanup/stop evidence.
        self.returned = True
        self.record('return_completed', {})
        self.pause_after_return()
        self.skills.stop_and_verify()
        self.finished = True
