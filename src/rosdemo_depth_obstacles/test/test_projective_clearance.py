import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
import numpy as np
p=Path(__file__).resolve().parents[1]/'scripts/projective_clearance.py'
s=importlib.util.spec_from_file_location('projective_clearance',p)
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

class ProjectiveClearance(unittest.TestCase):
    def check(self, depth, low=(-.05,-.05,.9), high=(.05,.05,1.)):
        return m.prove_free(depth, [[100,0,50,0],[0,100,50,0],[0,0,1,0]],
                            low, high, np.eye(3), np.zeros(3))
    def test_far_background_proves_free(self):
        self.assertEqual(self.check(np.full((100,100),2.))['state'],'free')
    def test_single_foreground_pixel_blocks_clear(self):
        d=np.full((100,100),2.);d[50,50]=.8
        self.assertEqual(self.check(d)['state'],'occupied_or_occluded')
    def test_missing_nan_and_out_of_range_do_not_prove_free(self):
        for value in (0.,float('nan'),float('inf'),6.1):
            d=np.full((100,100),2.);d[50,50]=value
            self.assertEqual(self.check(d)['state'],'unobserved')
    def test_partial_fov_does_not_prove_free(self):
        self.assertEqual(self.check(np.full((100,100),2.),(.4,0,.9),(.6,.1,1.))['state'],'outside_view')
    def test_endpoint_margin_retains_near_surface(self):
        self.assertEqual(self.check(np.full((100,100),1.04))['state'],'occupied_or_occluded')
    def test_padded_big_endian_mm_and_float_meters(self):
        msg=SimpleNamespace(encoding='16UC1',is_bigendian=True,width=2,height=1,step=6,data=b'\x03\xe8\x07\xd0\x00\x00')
        np.testing.assert_allclose(m.decode_depth(msg),[[1,2]])
        msg=SimpleNamespace(encoding='32FC1',is_bigendian=False,width=2,height=1,step=8,data=np.array([1.,2.],dtype='<f4').tobytes())
        np.testing.assert_allclose(m.decode_depth(msg),[[1,2]])
    def test_truncated_frame_rejected(self):
        with self.assertRaises(ValueError):m.decode_depth(SimpleNamespace(encoding='16UC1',is_bigendian=False,width=2,height=2,step=4,data=b'00'))
if __name__=='__main__':unittest.main()
