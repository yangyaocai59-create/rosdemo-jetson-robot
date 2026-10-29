import math,sys,unittest
from pathlib import Path
from types import SimpleNamespace as S
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from object_position import camera_point,transform_point

def info():return S(width=640,height=480,k=[400,0,320,0,400,240,0,0,1],d=[0,0,0,0,0],distortion_model='plumb_bob')
class Position(unittest.TestCase):
 def test_center_and_offset(self):
  np.testing.assert_allclose(camera_point({'depth_z_m':2,'box_xyxy':[300,220,340,260]},info()),[0,0,2])
  np.testing.assert_allclose(camera_point({'depth_z_m':2,'box_xyxy':[340,220,380,260]},info()),[.2,0,2])
 def test_depth_invalid_does_not_produce_position(self):
  for z in [None,float('nan'),0,-1]:
   with self.assertRaises(ValueError):camera_point({'depth_z_m':z,'box_xyxy':[300,220,340,260]},info())
 def test_invalid_calibration_and_box_rejected(self):
  i=info();i.distortion_model='unknown'
  with self.assertRaises(ValueError):camera_point({'depth_z_m':1,'box_xyxy':[300,220,340,260]},i)
  with self.assertRaises(ValueError):camera_point({'depth_z_m':1,'box_xyxy':[-1,0,30,20]},info())
 def test_tf_rotation_and_translation(self):
  q=S(x=0,y=0,z=math.sqrt(.5),w=math.sqrt(.5));t=S(x=2,y=3,z=1)
  np.testing.assert_allclose(transform_point(np.array([1.,0,0]),S(translation=t,rotation=q)),[2,4,1],atol=1e-7)
 def test_invalid_tf_rejected(self):
  with self.assertRaises(ValueError):transform_point(np.zeros(3),S(translation=S(x=0,y=0,z=0),rotation=S(x=0,y=0,z=0,w=0)))
if __name__=='__main__':unittest.main()
