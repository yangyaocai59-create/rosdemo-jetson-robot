"""Offline cooperative velocity arbitration candidate, not a ROS node.

No publisher, persistent ownership or authentication is implemented here. This
module must not be wired to a real base without an independent command watchdog,
exclusive routing, persistent ownership and integration/vehicle validation.
"""
import math
import secrets
import threading
import time

from framework.handoff import evaluate_handoff


def _number(value):return type(value) in (int,float) and math.isfinite(value)


class ArbiterConflict(RuntimeError):pass


class VelocityArbiterCandidate:
    def __init__(self,*,linear_limit,angular_limit,clock=time.monotonic):
        if not all(_number(v) and 0<v<=1 for v in (linear_limit,angular_limit)):
            raise ValueError('finite positive limits required')
        self.linear_limit=linear_limit;self.angular_limit=angular_limit;self.clock=clock
        self.lock=threading.RLock();self.state='free';self.owner=None;self.token=None
        self.command=None;self.gate=None;self.drain_started=None;self.last_seq=-1;self.last_clock=None

    def _now(self):
        now=self.clock()
        if not _number(now) or now<0 or (self.last_clock is not None and now<self.last_clock):
            if self.state=='active':self._drain(self.last_clock,'clock_invalid')
            raise ValueError('invalid or regressed monotonic clock')
        self.last_clock=now
        return now

    def _drain(self,now,reason):
        self.state='draining';self.drain_started=now;self.command=None;self.gate=None
        self.drain_reason=reason

    def grant(self,task_id,source,ttl_s,*,explicit_authorization):
        with self.lock:
            now=self._now()
            if self.state!='free':raise ArbiterConflict('previous owner has not completed handoff')
            if (explicit_authorization is not True or not isinstance(task_id,str) or not task_id or len(task_id)>128
                or source not in ('navigation','teleop') or not _number(ttl_s) or not 0<ttl_s<=2):
                raise ValueError('invalid grant request')
            self.owner={'task_id':task_id,'source':source,'deadline':now+ttl_s}
            self.token=secrets.token_urlsafe(24);self.state='active';self.command=None;self.gate=None;self.last_seq=-1
            return self.token

    def _owned(self,token,now):
        if self.state!='active' or not isinstance(token,str) or not secrets.compare_digest(token,self.token):
            raise ArbiterConflict('lease does not own the input')
        if now>=self.owner['deadline']:
            self._drain(now,'lease_expired');raise ArbiterConflict('lease expired')

    def renew(self,token,ttl_s):
        with self.lock:
            now=self._now();self._owned(token,now)
            if not _number(ttl_s) or not 0<ttl_s<=2:raise ValueError('invalid lease duration')
            self.owner['deadline']=now+ttl_s

    def update_gate(self,token,task_id,allowed):
        with self.lock:
            now=self._now();self._owned(token,now)
            if task_id!=self.owner['task_id']:raise ArbiterConflict('gate task mismatch')
            if allowed is not True:
                self._drain(now,'gate_closed');return
            self.gate={'received':now}

    def submit(self,token,source,seq,linear,angular):
        with self.lock:
            now=self._now();self._owned(token,now)
            if (source!=self.owner['source'] or type(seq) is not int or seq<=self.last_seq
                or not _number(linear) or not _number(angular)
                or abs(linear)>self.linear_limit or abs(angular)>self.angular_limit):
                self._drain(now,'invalid_command');raise ValueError('invalid or replayed command')
            if self.gate is None or not 0<=now-self.gate['received']<=.3:
                self._drain(now,'gate_stale');raise ArbiterConflict('fresh gate required')
            self.last_seq=seq;self.command={'linear':linear,'angular':angular,'received':now}

    def tick(self):
        with self.lock:
            try:now=self._now()
            except ValueError:return {'linear':0.,'angular':0.,'state':self.state}
            if self.state=='active':
                reason=None
                if now>=self.owner['deadline']:reason='lease_expired'
                elif self.gate is None or not 0<=now-self.gate['received']<=.3:reason='gate_stale'
                elif self.command is None or not 0<=now-self.command['received']<=.25:reason='command_stale'
                if reason:self._drain(now,reason)
                else:return {'linear':self.command['linear'],'angular':self.command['angular'],'state':'active'}
            return {'linear':0.,'angular':0.,'state':self.state}

    def request_release(self,token):
        with self.lock:
            now=self._now();self._owned(token,now);self._drain(now,'owner_release')
            return self.drain_started

    def finish_handoff(self,evidence):
        with self.lock:
            now=self._now()
            if self.state!='draining':raise ArbiterConflict('no draining owner')
            if not isinstance(evidence,dict) or evidence.get('handoff_requested_monotonic_s')!=self.drain_started:
                raise ArbiterConflict('handoff does not match current drain')
            result=evaluate_handoff(self.owner['task_id'],evidence,now)
            if not result['can_release']:return result
            self.state='free';self.owner=None;self.token=None;self.command=None;self.gate=None;self.drain_started=None
            return result
