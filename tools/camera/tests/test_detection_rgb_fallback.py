import ast,collections,json,time,unittest
from pathlib import Path
from types import SimpleNamespace as S
import numpy as np
class RGBFallback(unittest.TestCase):
 def run_tick(self,depth=False,age=.1):
  src=Path(__file__).resolve().parents[1]/'detect_objects.py'
  fn=next(n for n in ast.parse(src.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='tick')
  stamp=10_000_000_000;published=[]
  color=S(height=2,width=2,step=6,data=bytes(12),header=S(frame_id='optical'))
  frame={'color':color}
  if depth:frame['depth']=S(height=2,width=2,step=4,data=np.full((2,2),1000,dtype='<u2').tobytes(),is_bigendian=False,header=S(frame_id='optical'))
  ns=dict(time=time,json=json,np=np,frames={stamp:frame},last_stamp=0,last_pair_time=0,last_empty=0,last_preview=0,last_target_log=0,
    n=S(get_clock=lambda:S(now=lambda:S(nanoseconds=stamp+int(age*1e9)))),target='all',
    detector=S(detect=lambda rgb:[{'class_id':1,'label':'bottle'}]),
    attach_depth=lambda objs,d:[dict(o,depth_z_m=float(d[0,0])/1000) for o in objs],
    String=lambda **kw:S(**kw),output=S(publish=lambda m:published.append(json.loads(m.data))),image=S(get_subscription_count=lambda:0))
  exec(compile(ast.Module(body=[fn],type_ignores=[]),str(src),'exec'),ns);ns['tick']();return published
 def test_rgb_without_depth_still_detects(self):
  m=self.run_tick()[0];self.assertEqual(m['status'],'ok');self.assertFalse(m['depth_matched']);self.assertIsNone(m['objects'][0]['depth_z_m'])
 def test_matched_depth_preserved(self):
  m=self.run_tick(True)[0];self.assertTrue(m['depth_matched']);self.assertEqual(m['objects'][0]['depth_z_m'],1)
 def test_stale_and_future_rgb_rejected(self):
  for age in (-.1,2):self.assertEqual(self.run_tick(age=age)[0]['status'],'stale')
