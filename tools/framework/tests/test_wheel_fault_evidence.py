import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.wheel_fault_evidence import build

class WheelFaultEvidence(unittest.TestCase):
 def test_window_is_bounded_and_does_not_invent_wheel_targets(self):
  rows={'/cmd_vel':[{'receive_wall_s':90,'vx':.1},{'receive_wall_s':103,'vx':.2}],
        '/joint_states':[{'receive_wall_s':100,'velocity':[0,1,1,1]}],
        '/diagnostics':[{'receive_wall_s':100.1,'name':'rosdemo_base/chassis','values':{'runtime_fault_name':'HEALTH_MANAGER'}},
                        {'receive_wall_s':100.2,'name':'other','values':{}}]}
  out=build(rows,100)
  self.assertEqual(len(out['samples']),3);self.assertFalse(out['wheel_targets_available'])
  self.assertFalse(out['physical_wheel_mapping_verified']);self.assertFalse(out['motion_submitted'])
  self.assertEqual(out['samples'][0]['receive_wall_s'],90)
 def test_truncation_is_explicit_and_invalid_time_rejected(self):
  rows={'/joint_states':[{'receive_wall_s':100+i*.01,'velocity':[0]*4} for i in range(10)]}
  out=build(rows,100,max_rows=3);self.assertTrue(out['truncated']);self.assertEqual(len(out['samples']),3)
  with self.assertRaises(ValueError):build(rows,float('nan'))

if __name__=='__main__':unittest.main()
