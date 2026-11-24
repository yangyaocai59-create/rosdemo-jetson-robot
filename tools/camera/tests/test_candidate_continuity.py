import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from candidate_continuity import CandidateContinuity
from search_policy import latest_frame,object_candidate,repeated_object,append_live_detection
from observation_decision import decide

class Continuity(unittest.TestCase):
 def frame(self,stamp=10_000_000_000):
  return {'status':'ok','stamp_ns':stamp,'image_width':640,'image_height':480,'objects':[{'label':'bottle','confidence':.8,'depth_z_m':.8,'box_xyxy':[200,100,250,200]}]}
 def test_short_gap_only_allows_one_stationary_recheck(self):
  m=self.frame();h=CandidateContinuity('bottle');h.observe(m,m['stamp_ns'])
  now=m['stamp_ns']+1_200_000_000
  self.assertIsNone(object_candidate(m,now))
  self.assertTrue(h.should_recheck(now,False))
  self.assertFalse(h.should_recheck(now,False))
  self.assertFalse(repeated_object([m],now))
  self.assertFalse(hasattr(h,'box'))
 def test_long_loss_future_wrong_target_and_new_view_are_not_reused(self):
  m=self.frame();h=CandidateContinuity('bottle');h.observe(m,m['stamp_ns'])
  self.assertFalse(h.should_recheck(m['stamp_ns']+2_000_000_001,False))
  self.assertFalse(h.should_recheck(m['stamp_ns']-1,False))
  self.assertFalse(CandidateContinuity('bottle').should_recheck(m['stamp_ns'],False))
  wrong=copy.deepcopy(m);wrong['objects'][0]['label']='apple'
  empty=CandidateContinuity('bottle');empty.observe(wrong,m['stamp_ns'])
  self.assertFalse(empty.should_recheck(m['stamp_ns'],False))
 def test_live_candidate_and_duplicates_do_not_trigger_recheck(self):
  m=self.frame();h=CandidateContinuity('bottle');h.observe(m,m['stamp_ns']);h.observe(m,m['stamp_ns'])
  self.assertFalse(h.should_recheck(m['stamp_ns'],True))
  self.assertEqual(h.last_stamp_ns,m['stamp_ns'])
 def test_new_empty_frame_blocks_recent_candidate_center_and_confirmation(self):
  # Three good observations followed by an empty frame in the same second.
  start=10_000_000_000
  good=[self.frame(start+i*100_000_000) for i in range(3)]
  empty=dict(self.frame(start+300_000_000),objects=[])
  now=empty['stamp_ns']
  # A delayed earlier message must not override the newer empty result.
  history=good+[empty,good[-1]]
  latest=latest_frame(history,now)
  self.assertIs(latest,empty)
  self.assertIsNone(object_candidate(latest,now))
  self.assertFalse(repeated_object(history,now))
  camera={'frame_id':'optical','stamp_ns':now,'cx':320,'width':640}
  self.assertEqual(decide(None,camera,False,0,10,600)['decision'],'observe_again')
 def test_reappearance_requires_new_consecutive_confirmations(self):
  start=10_000_000_000
  history=[self.frame(start+i*100_000_000) for i in range(3)]
  history.append(dict(self.frame(start+300_000_000),objects=[]))
  reappeared=self.frame(start+400_000_000)
  history.append(reappeared)
  self.assertIsNotNone(object_candidate(latest_frame(history,reappeared['stamp_ns']),reappeared['stamp_ns']))
  self.assertFalse(repeated_object(history,reappeared['stamp_ns']))
  history.extend(self.frame(start+i*100_000_000) for i in (5,6))
  self.assertTrue(repeated_object(history,history[-1]['stamp_ns']))
 def test_expired_frame_never_returns_a_candidate(self):
  old=self.frame()
  latest=latest_frame([old],old['stamp_ns']+1_000_000_001)
  self.assertIsNone(object_candidate(latest,old['stamp_ns']+1_000_000_001))
  self.assertFalse(repeated_object([old],old['stamp_ns']+1_000_000_001))
 def test_stale_stream_clears_previously_fresh_candidate(self):
  m=self.frame();frames=[]
  self.assertTrue(append_live_detection(frames,m,m['stamp_ns'],0))
  self.assertFalse(append_live_detection(frames,{'status':'stale','objects':[]},m['stamp_ns']+100_000_000,0))
  self.assertEqual(frames,[])
  self.assertIsNone(latest_frame(frames,m['stamp_ns']+100_000_000))
  self.assertFalse(repeated_object(frames,m['stamp_ns']+100_000_000))
if __name__=='__main__':unittest.main()
