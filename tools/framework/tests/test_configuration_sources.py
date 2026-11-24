"""Pending offline validation; only reads temporary files."""
import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.config_inventory import inventory
from framework.result_contract import normalize
from framework.task_summary import summary

class ConfigurationSources(unittest.TestCase):
 def test_missing_files_are_visible_not_runtime_readiness(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'config').mkdir();(root/'config/robot_policy.json').write_text('{}')
   data=inventory(root)
   self.assertFalse(data['editable']);self.assertFalse(data['effective_runtime_parameters_verified'])
   rows=[r for g in data['groups'] for r in g['sources']]
   row=next(r for r in rows if r['path']=='config/robot_policy.json')
   self.assertIsNotNone(row['sha256']);self.assertIsNone(row['read_error'])
   self.assertTrue(any(r['read_error']=='FileNotFoundError' for r in rows))
 def test_photo_metadata_is_not_saved_photo(self):
  result={'returned':True,'stopped_verified':True,'photo':{'saved':False,'reason':'no depth'}}
  self.assertEqual(normalize(result,'find_object')['failure']['code'],'TARGET_NOT_CONFIRMED')
  value=summary({'task':'find_object','state':'finished','result':result})
  self.assertNotIn('可查看本轮照片',value['next_step'])
  self.assertEqual(value['checks'][0]['status'],'未确认')

if __name__=='__main__':unittest.main()
