import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.runtime_parameters import collect,compare_yaml,NODES

class RuntimeParameters(unittest.TestCase):
 def test_absent_nodes_never_imply_readiness(self):
  def missing(node,names):raise TimeoutError()
  r=collect(missing)
  self.assertFalse(r['allowlist_complete']);self.assertFalse(r['localization_ready_verified'])
  self.assertEqual(len(r['nodes']),len(NODES))
  self.assertTrue(all(n['status']=='unavailable' for n in r['nodes']))
 def test_missing_parameter_and_malformed_response(self):
  r=collect(lambda node,names:[None]*len(names))
  self.assertFalse(r['allowlist_complete'])
  self.assertTrue(all(v['status']=='not_set' for n in r['nodes'] for v in n['parameters'].values()))
  self.assertTrue(all(n['status']=='unavailable' for n in collect(lambda node,names:[])['nodes']))
 def test_allowlist_only_and_no_change(self):
  calls=[]
  def read(node,names):calls.append((node,names));return [True]*len(names)
  r=collect(read)
  self.assertEqual(calls,list(NODES.items()));self.assertTrue(r['allowlist_complete'])
  self.assertFalse(r['parameters_changed']);self.assertFalse(r['motion_submitted'])
 def test_reference_is_not_automatic_override(self):
  r=collect(lambda node,names:[True]*len(names))
  doc={'rosdemo_base_driver':{'ros__parameters':{'publish_tf':False,'geometry':{'track_width_m':.395}}}}
  c=compare_yaml(r,doc)
  row=next(x for x in c['parameters'] if x['parameter']=='publish_tf' and x['node']=='/rosdemo_base_driver')
  self.assertEqual(row['status'],'different');self.assertFalse(c['automatic_changes'])
  self.assertTrue(any(x['status']=='not_in_reference' for x in c['parameters']))
  with self.assertRaises(ValueError):compare_yaml(r,[])
if __name__=='__main__':unittest.main()
