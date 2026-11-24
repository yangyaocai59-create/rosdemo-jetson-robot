import ast,collections,json,time,unittest,sys
from pathlib import Path
from types import SimpleNamespace as S
import numpy as np
import cv2
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from frame_buffer import FrameBuffer
from vision_metrics import VisionMetrics
class RGBFallback(unittest.TestCase):
 def run_tick(self,depth=False,age=.1,late_depth=False,jpeg=False,conflict_depth=False,conflict_color=False):
  src=Path(__file__).resolve().parents[1]/'detect_objects.py'
  fn=next(n for n in ast.parse(src.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='tick')
  stamp=10_000_000_000;published=[]
  color=S(height=2,width=2,step=6,data=bytes(12),header=S(frame_id='optical'))
  frame={'color':color}
  if depth:frame['depth']=S(height=2,width=2,step=4,data=np.full((2,2),1000,dtype='<u2').tobytes(),is_bigendian=False,header=S(frame_id='optical'))
  buffer=FrameBuffer()
  for key,value in frame.items():buffer.receive(stamp,key,value)
  def detect(rgb,conf):
   if late_depth:buffer.receive(stamp,'depth',S(height=2,width=2,step=4,data=np.full((2,2),1250,dtype='<u2').tobytes(),is_bigendian=False,header=S(frame_id='optical')))
   if conflict_depth:buffer.receive(stamp,'depth',S(height=2,width=2,step=4,data=np.full((2,2),1500,dtype='<u2').tobytes(),is_bigendian=False,header=S(frame_id='optical')))
   if conflict_color:buffer.receive(stamp,'color',S(height=2,width=2,step=6,data=bytes([1]*12),header=S(frame_id='optical')))
   return [{'class_id':1,'label':'bottle'}]
  self.previews=[];self.source_header=color.header
  ns=dict(BOTTLE_CONFIRMATION_CONFIDENCE=.35,detector_instance_id='offline-instance',SEARCH={'supported_targets':{'bottle':'瓶子'}},evidence_transport=S(submit=lambda *_:None),time=time,json=json,np=np,cv2=cv2,annotate=lambda rgb,objects:rgb,CompressedImage=S,frames=buffer,metrics=VisionMetrics(),last_pair_time=0,last_empty=0,last_preview=0,last_target_log=0,
    n=S(get_clock=lambda:S(now=lambda:S(nanoseconds=stamp+int(age*1e9)))),target='all',
    detector=S(detect=detect),
    attach_depth=lambda objs,d:[dict(o,depth_z_m=float(d[0,0])/1000) for o in objs],
    String=lambda **kw:S(**kw),output=S(publish=lambda m:published.append(json.loads(m.data))),image=S(get_subscription_count=lambda:0),compressed=S(get_subscription_count=lambda:int(jpeg),publish=self.previews.append))
  exec(compile(ast.Module(body=[fn],type_ignores=[]),str(src),'exec'),ns);ns['tick']();return published
 def test_rgb_without_depth_still_detects(self):
  m=self.run_tick()[0];self.assertEqual(m['status'],'ok');self.assertEqual(m['detector_instance_id'],'offline-instance');self.assertFalse(m['depth_matched']);self.assertIsNone(m['objects'][0]['depth_z_m'])
 def test_matched_depth_preserved(self):
  m=self.run_tick(True)[0];self.assertTrue(m['depth_matched']);self.assertEqual(m['objects'][0]['depth_z_m'],1)
 def test_depth_received_during_inference_is_used(self):
  m=self.run_tick(late_depth=True)[0];self.assertTrue(m['depth_matched']);self.assertEqual(m['objects'][0]['depth_z_m'],1.25)
 def test_conflicting_depth_does_not_poison_rgb_detection(self):
  m=self.run_tick(depth=True,conflict_depth=True)[0];self.assertEqual(m['status'],'ok');self.assertFalse(m['depth_matched']);self.assertIsNone(m['objects'][0]['depth_z_m'])
 def test_conflicting_rgb_never_publishes_detection(self):
  self.assertEqual(self.run_tick(conflict_color=True)[0]['status'],'stale')
 def test_stale_and_future_rgb_rejected(self):
  for age in (-.1,2):self.assertEqual(self.run_tick(age=age)[0]['status'],'stale')
 def test_preview_preserves_source_header_and_is_demand_driven(self):
  self.run_tick();self.assertEqual(self.previews,[])
  self.run_tick(jpeg=True)
  self.assertEqual(len(self.previews),1)
  self.assertIs(self.previews[0].header,self.source_header)
  self.assertEqual(cv2.imdecode(np.frombuffer(self.previews[0].data,np.uint8),cv2.IMREAD_COLOR).shape,(2,2,3))
