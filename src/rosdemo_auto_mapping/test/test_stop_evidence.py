import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.stop_evidence import WheelStopTracker,MappingStopHandoff


class Future:
 def __init__(self,value=None,done=False):self.value=value;self.ready=done
 def done(self):return self.ready
 def result(self):return self.value


class Handle:
 accepted=True
 def __init__(self):self.status=2;self.cancel_count=0;self.result_future=Future()
 def cancel_goal_async(self):self.cancel_count+=1;return Future(SimpleNamespace(return_code=0),True)
 def get_result_async(self):return self.result_future


def test_stop_requires_consecutive_actual_new_samples():
 tracker=WheelStopTracker()
 for i in range(12):tracker.observe(10+i*.1,1000+i,[0.,0.,0.,0.])
 assert tracker.stopped(11.11)
 assert not tracker.stopped(11.7)
 tracker.observe(11.8,1012,[0.,0.,0.,0.])
 assert not tracker.stopped(11.8)
 tracker.reset()
 for i in range(12):tracker.observe(20+i*.1,1000,[0.,0.,0.,0.])
 assert not tracker.stopped(21.11) # Replay of one source stamp.
 tracker.reset()
 for i in range(12):tracker.observe(30+i*.1,1000+i,[0.,0.,0.,float('nan')])
 assert not tracker.stopped(31.11)


def test_pause_ack_and_disabled_state_are_both_required():
 pause=Future(SimpleNamespace(success=True),True)
 handoff=MappingStopHandoff(10.,pause)
 assert not handoff.poll(10.1,{'enabled':False},10.05)['verified']
 assert handoff.poll(10.2,{'enabled':False},10.15)['verified']
 assert not handoff.poll(10.2,{'enabled':True},10.15)['verified']
 assert not handoff.poll(12.,{'enabled':False},10.15)['verified']
 assert not MappingStopHandoff(10.,None).poll(10.2,{'enabled':False},10.15)['verified']


def test_late_goal_requires_terminal_after_cancel_acceptance():
 pause=Future(SimpleNamespace(success=True),True);send=Future();handle=Handle()
 handoff=MappingStopHandoff(10.,pause,send_future=send)
 handoff.poll(10.1,{'enabled':False},10.1)
 assert not handoff.poll(10.2,{'enabled':False},10.15)['verified']
 send.value=handle;send.ready=True
 result=handoff.poll(10.3,{'enabled':False},10.2)
 assert handle.cancel_count==1 and not result['verified'] and not result['goal_terminal_or_absent']
 handle.result_future.value=SimpleNamespace(status=5);handle.result_future.ready=True
 result=handoff.poll(10.4,{'enabled':False},10.3)
 assert result['verified'] and result['goal_terminal_status']==5


def test_uncertain_or_malformed_goal_never_completes_handoff():
 pause=Future(SimpleNamespace(success=True),True)
 for handoff in (MappingStopHandoff(10.,pause,goal_unknown=True),
                 MappingStopHandoff(10.,pause,send_future=Future(None,True))):
  handoff.poll(10.1,{'enabled':False},10.1)
  assert not handoff.poll(10.2,{'enabled':False},10.15)['verified']


def test_status_identity_error_does_not_crash_or_become_handoff_after_recovery():
 class Uncertain(Handle):
  def __init__(self):self.fail=True;self.cancel_count=0;self.result_future=Future()
  @property
  def status(self):
   if self.fail:raise RuntimeError('owned action identity changed')
   return 5
 pause=Future(SimpleNamespace(success=True),True);handle=Uncertain()
 handoff=MappingStopHandoff(10.,pause,handle=handle)
 value=handoff.poll(10.1,{'enabled':False},10.1)
 assert value['goal_error']=='RuntimeError' and not value['verified']
 assert handle.cancel_count==1
 handle.fail=False
 value=handoff.poll(10.2,{'enabled':False},10.15)
 assert value['pause_state_observed'] and value['goal_terminal_status']==5
 assert not value['goal_terminal_or_absent'] and not value['verified']
