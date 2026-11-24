"""Written for the next authorized validation window; no service launched."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.service_identity import ServiceIdentity

class Identity(unittest.TestCase):
 def test_changes_do_not_claim_loaded_code_or_restart(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   for name in ('config/robot_policy.json','tools/tasks/index.html','tools/tasks/task.js','tools/tasks/task.css'):
    path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('initial')
   service=ServiceIdentity(root);first=service.snapshot()
   self.assertEqual(first['comparison'],'unchanged')
   (root/'tools/tasks/task.js').write_text('changed')
   service.checked_monotonic=-100
   second=service.snapshot()
   self.assertEqual(second['comparison'],'changed')
   self.assertEqual(second['changed_files'],['tools/tasks/task.js'])
   self.assertEqual(first['instance_id'],second['instance_id'])
   self.assertFalse(second['automatic_restart']);self.assertFalse(second['loaded_python_bytecode_verified'])
   second['changed_files'].clear()
   self.assertTrue(service.snapshot()['changed_files'])
 def test_unreadable_baseline_does_not_report_unchanged(self):
  with tempfile.TemporaryDirectory() as d:
   self.assertEqual(ServiceIdentity(d).snapshot()['comparison'],'incomplete')

if __name__=='__main__':unittest.main()
