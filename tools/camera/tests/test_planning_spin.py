import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from prepare_object_search import prepare_with_spin


class PlanningSpin(unittest.TestCase):
 def test_services_callbacks_while_same_plan_is_computed(self):
  ready=threading.Event();release=threading.Event();spins=[]
  checkpoint={'map':'unchanged'};snapshot={'robot_pose':[1,2,3]};expected={'stations':[1,2]}
  def planner(c,s,**kwargs):
   self.assertEqual(c,checkpoint);self.assertEqual(s,snapshot);self.assertIsNot(c,checkpoint);self.assertIsNot(s,snapshot);ready.set()
   if not release.wait(2):raise TimeoutError('spin was not called')
   return expected
  def spin(seconds):
   spins.append(seconds)
   if ready.wait(1):release.set()
  with patch('prepare_object_search.prepare',planner):
   result=prepare_with_spin(checkpoint,snapshot,spin)
  self.assertIs(result,expected);self.assertTrue(spins)

 def test_planner_failure_propagates(self):
  def planner(*_,**kw):raise ValueError('invalid map')
  with patch('prepare_object_search.prepare',planner):
   with self.assertRaisesRegex(ValueError,'invalid map'):
    prepare_with_spin({}, {}, lambda _:None)


if __name__=='__main__':unittest.main()


def test_cancel_does_not_join_blocked_planning_worker():
 import time
 release=threading.Event();entered=threading.Event();finished=threading.Event()
 class OperatorCancelled(Exception):pass
 def blocked(*args,**kw):
  entered.set();release.wait(2);finished.set();return {'late':True}
 def spin(_):
  assert entered.wait(1)
  raise OperatorCancelled()
 started=time.monotonic()
 try:
  with patch('prepare_object_search.prepare',blocked):
   try:prepare_with_spin({}, {}, spin)
   except OperatorCancelled:pass
   else:raise AssertionError('cancel swallowed')
  assert not finished.is_set() and time.monotonic()-started<1
 finally:release.set();assert finished.wait(1)


def test_planning_timeout_is_bounded_and_inputs_are_frozen():
 import time
 release=threading.Event();observed=[];finished=threading.Event()
 inputs={'robot_pose':[1,2,3]}
 def blocked(c,s,**kw):
  release.wait(1);observed.append(s);finished.set();return {}
 def spin(_):inputs['robot_pose'][0]=99;time.sleep(.001)
 try:
  with patch('prepare_object_search.prepare',blocked):
   import pytest
   with pytest.raises(TimeoutError):prepare_with_spin({},inputs,spin,timeout_s=.03)
 finally:release.set();assert finished.wait(1)
 assert observed[0]['robot_pose']==[1,2,3]


def test_astar_checks_cancellation_during_large_search():
 import numpy as np
 import pytest
 from preview_object_mission import astar
 safe=np.ones((100,100),dtype=bool);safe[98,:]=False
 calls=[]
 class Cancelled(Exception):pass
 def check():
  calls.append(1)
  if len(calls)>=3:raise Cancelled()
 with pytest.raises(Cancelled):astar(safe,(0,0),(99,99),check_cancelled=check)
 assert len(calls)==3
