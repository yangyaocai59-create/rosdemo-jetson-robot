import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.fault_attribution import nearby_base_fault
from framework.result_contract import normalize
from framework.task_summary import summary


class FaultAttribution(unittest.TestCase):
 def setUp(self):
  self.nav={'status':5,'phase':'return','observed_unix_s':100.0}
  self.diag={'topic':'/diagnostics','name':'rosdemo_base/chassis','receive_wall_s':100.1,
             'values':{'runtime_state_name':'FAULT','runtime_fault_name':'HEALTH_MANAGER'}}
  self.state={'topic':'/exploration/state','receive_wall_s':99.9,'status_schema_version':2,
              'ready_error_code':'BASE_FAULT','ready_error':'Base fault: HEALTH_MANAGER'}
 def test_nearby_base_diagnostic_is_preserved_not_proven_cause(self):
  evidence=nearby_base_fault(self.nav,[self.state,self.diag])
  self.assertEqual(evidence['name'],'HEALTH_MANAGER')
  self.assertEqual(evidence['source'],'chassis_diagnostic')
  self.assertEqual(evidence['relation'],'nearby_in_time_not_proven_cause')
  self.assertEqual(nearby_base_fault(self.nav,[self.state])['source'],'supervisor_state')
 def test_unrelated_old_or_invalid_evidence_is_not_attributed(self):
  for nav,rows in [({'status':4,'observed_unix_s':100},[self.diag]),
                   ({'status':5,'observed_unix_s':float('nan')},[self.diag]),
                   (self.nav,[dict(self.diag,receive_wall_s=97.9)]),
                   (self.nav,[dict(self.diag,receive_wall_s=102.1)]),
                   (self.nav,[dict(self.diag,values={'runtime_state_name':'IDLE','runtime_fault_name':'NONE'})]),
                   (self.nav,[dict(self.state,status_schema_version=1)]),
                   (self.nav,[None,dict(self.diag,values=None)])]:
   with self.subTest(nav=nav,rows=rows):self.assertIsNone(nearby_base_fault(nav,rows))
 def test_stop_unverified_keeps_priority_and_raw_navigation_status(self):
  evidence=nearby_base_fault(self.nav,[self.diag])
  r={'error':'Navigation failed: 5','returned':False,'stopped_verified':True,
     'navigation_result':self.nav,'base_fault_evidence':evidence,
     'navigation_error_detail':{'code':'RETURN_FAILED','module':'navigation','reason':'NAVIGATION_RESULT_FAILED'},
     'error_detail':{'code':'BASE_FAULT','module':'base','reason':'BASE_FAULT_NEAR_NAVIGATION_FAILURE'}}
  result=normalize(r,'find_object')
  self.assertEqual(result['failure']['code'],'BASE_FAULT')
  self.assertEqual(result['navigation_result']['status'],5)
  self.assertEqual(result['error'],'Navigation failed: 5')
  explanation=summary({'task':'find_object','state':'finished','result':r})
  self.assertIn('HEALTH_MANAGER',explanation['explanation'])
  self.assertIn('具体触发原因仍需核查',explanation['explanation'])
  r['stopped_verified']=False
  result=normalize(r,'find_object')
  self.assertEqual(result['failure']['code'],'STOP_UNVERIFIED')
  self.assertEqual(result['base_fault_evidence']['name'],'HEALTH_MANAGER')


if __name__=='__main__':unittest.main()
