import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from observation_decision import decide
class ObservationDecision(unittest.TestCase):
 def setUp(self):
  self.c={'frame_id':'optical','stamp_ns':10_000_000_000,'box_xyxy':[300,100,340,200]}
  self.k={'frame_id':'optical','stamp_ns':10_000_000_000,'cx':320,'width':640}
 def test_confirmation_required_even_when_centered(self):
  self.assertEqual(decide(self.c,self.k,False,0,10,600)['decision'],'observe_again')
  self.assertEqual(decide(self.c,self.k,True,0,10,600)['decision'],'capture')
 def test_one_turn_budget_and_deadline_preserved(self):
  self.c['box_xyxy']=[400,100,440,200]
  self.assertEqual(decide(self.c,self.k,True,0,10,600)['decision'],'center')
  self.assertEqual(decide(self.c,self.k,True,1,10,600)['decision'],'finish_unconfirmed')
  self.assertEqual(decide(self.c,self.k,True,0,481,600)['decision'],'finish_unconfirmed')
 def test_camera_time_and_missing_data(self):
  self.assertEqual(decide(None,self.k,True,0,10,600)['decision'],'observe_again')
  self.k['stamp_ns']+=1_000_000_001
  d=decide(self.c,self.k,True,0,10,600)
  self.assertEqual(d['decision'],'finish_unconfirmed');self.assertFalse(d['motion_submitted'])
if __name__=='__main__':unittest.main()
