"""Bounded mapping stop evidence; not a hardware safety mechanism."""
import math
from collections import deque


def number(value):return type(value) in (int,float) and math.isfinite(value)


class WheelStopTracker:
    def __init__(self):self.reset()
    def reset(self):self.samples=deque(maxlen=100);self.last_received=None;self.last_source=None
    def observe(self,received,source,velocity):
        valid=(number(received) and received>=0 and number(source) and source>0
               and isinstance(velocity,(tuple,list)) and len(velocity)==4
               and all(number(v) and abs(v)<1e-6 for v in velocity))
        if not valid:self.reset();return
        if self.last_received is not None and (received<=self.last_received or received-self.last_received>.2 or source<=self.last_source):
            self.reset()
        self.samples.append(received);self.last_received=received;self.last_source=source
    def stopped(self,now):
        return self.evidence(now)['verified']
    def evidence(self,now):
        if not number(now) or not self.samples:
            return {'verified':False,'reason':'no_samples_or_invalid_clock','sample_count':len(self.samples)}
        age=now-self.samples[-1];span=self.samples[-1]-self.samples[0]
        valid=0<=age<.5 and len(self.samples)>=6 and span>=1.
        reason='continuous_zero_observed' if valid else 'sample_stale_or_insufficient'
        return {'verified':bool(valid),'reason':reason,'sample_count':len(self.samples),'span_s':span,'last_age_s':age}


class MappingStopHandoff:
    """Poll pause and exact goal terminal; never equate cancel ack with done."""
    def __init__(self,started,pause_future,send_future=None,handle=None,result_future=None,goal_unknown=False):
        self.started=started;self.pause_future=pause_future;self.pause_ack_time=None
        self.send_future=send_future;self.handle=handle;self.result_future=result_future
        self.goal_unknown=goal_unknown or bool(send_future is not None and handle is not None)
        self.cancel_sent=False;self.goal_error=None

    def poll(self,now,supervisor,super_received):
        pause_ack=False
        if self.pause_future is not None:
            try:
                if self.pause_future.done():
                    result=self.pause_future.result();pause_ack=bool(result is not None and result.success is True)
                    if pause_ack and self.pause_ack_time is None:self.pause_ack_time=now
            except Exception:pass
        pause_observed=bool(pause_ack and isinstance(supervisor,dict) and supervisor.get('enabled') is False
                            and number(super_received) and self.pause_ack_time<=super_received<=now
                            and now-super_received<=1.6)
        if self.send_future is not None and self.send_future.done():
            try:
                handle=self.send_future.result()
                if handle is None:self.goal_unknown=True
                elif handle.accepted:self.handle=handle
            except Exception:self.goal_unknown=True
            self.send_future=None
        terminal=None
        if self.handle is not None:
            try:status=getattr(self.handle,'status',None)
            except Exception as exc:
                # The shared transport can reject a mismatched UUID or a
                # conflicting terminal while reading status. Keep unknown
                # ownership sticky; a later getter value must not erase it.
                self.goal_unknown=True;self.goal_error=type(exc).__name__;status=None
            if type(status) is int and status in (4,5,6):terminal=status
            else:
                if not self.cancel_sent:
                    self.cancel_sent=True
                    try:self.handle.cancel_goal_async()
                    except Exception as exc:self.goal_error=type(exc).__name__
                if self.result_future is None:
                    try:self.result_future=self.handle.get_result_async()
                    except Exception as exc:self.goal_error=type(exc).__name__
                if self.result_future is not None and self.result_future.done():
                    try:
                        status=self.result_future.result().status
                        if type(status) is int and status in (4,5,6):terminal=status
                    except Exception as exc:self.goal_error=type(exc).__name__
        goal_done=not self.goal_unknown and self.send_future is None and (self.handle is None or terminal is not None)
        return {'verified':bool(pause_observed and goal_done),'pause_acknowledged':pause_ack,
                'pause_state_observed':pause_observed,'goal_terminal_or_absent':goal_done,
                'goal_pending_acceptance':self.send_future is not None,'goal_terminal_status':terminal,
                'goal_error':self.goal_error}
