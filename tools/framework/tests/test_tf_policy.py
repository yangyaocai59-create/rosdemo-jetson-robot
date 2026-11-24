import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.tf_policy import max_age

class TfPolicy(unittest.TestCase):
 def test_new_and_old_supervisors(self):
  self.assertEqual(max_age({'tf_max_age_s':1.0}),1.0)
  self.assertEqual(max_age({}),.7)
  self.assertEqual(max_age({'tf_max_age_s':.5}),.5)
 def test_remote_cannot_increase_local_cap(self):
  self.assertEqual(max_age({'tf_max_age_s':20}),1.0)
  for value in (None,False,'1.0',float('nan'),float('inf'),-1):
   self.assertEqual(max_age({'tf_max_age_s':value}),.7)
if __name__=='__main__':unittest.main()
