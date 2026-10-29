import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import repeated_bottle,valid_bottle
class SearchPolicy(unittest.TestCase):
 def setUp(self):
  self.now=10_000_000_000
  self.messages=[{'status':'ok','stamp_ns':self.now-i*100_000_000,'objects':[{'label':'bottle','confidence':.85,'depth_z_m':.8,'box_xyxy':[100,100,140,200]}]} for i in range(3)]
 def test_confirm(self):self.assertTrue(repeated_bottle(self.messages,self.now))
 def test_requested_confidence_boundary(self):
  for m in self.messages:m['objects'][0]['confidence']=.35
  self.assertTrue(repeated_bottle(self.messages,self.now))
  self.messages[0]['objects'][0]['confidence']=.349
  self.assertFalse(repeated_bottle(self.messages,self.now))
 def test_duplicate(self):self.assertFalse(repeated_bottle([self.messages[0]]*3,self.now))
 def test_stale(self):self.assertFalse(repeated_bottle(self.messages,self.now+2_000_000_000))
 def test_future(self):self.assertIsNone(valid_bottle(self.messages[0],self.now-1))
 def test_wrong_class(self):
  for m in self.messages:m['objects'][0]['label']='airplane'
  self.assertFalse(repeated_bottle(self.messages,self.now))
 def test_ambiguous(self):
  for m in self.messages:m['objects']*=2
  self.assertFalse(repeated_bottle(self.messages,self.now))
 def test_invalid_depth(self):
  for z in (None,float('nan'),float('inf'),.2,4):
   m=copy.deepcopy(self.messages[0]);m['objects'][0]['depth_z_m']=z;self.assertIsNone(valid_bottle(m,self.now))
 def test_edge(self):
  self.messages[0]['objects'][0]['box_xyxy'][0]=1
  self.assertFalse(repeated_bottle(self.messages,self.now))
 def test_depth_jump(self):
  self.messages[0]['objects'][0]['depth_z_m']=1.2
  self.assertFalse(repeated_bottle(self.messages,self.now))
 def test_box_jump(self):
  self.messages[0]['objects'][0]['box_xyxy']=[300,100,340,200]
  self.assertFalse(repeated_bottle(self.messages,self.now))
if __name__=='__main__':unittest.main()
