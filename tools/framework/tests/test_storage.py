"""Pending validation: temporary data only, never removes user files."""
import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.storage import StorageOverview
class Storage(unittest.TestCase):
 def test_workspace_and_ros_logs_are_accounted_without_deletion(self):
  with tempfile.TemporaryDirectory() as d:
   home=Path(d)
   for rel in ('rosdemo_jetson_ws/logs','.ros/log'):
    p=home/rel;p.mkdir(parents=True);(p/'run.log').write_bytes(b'log')
   rows={r['directory']:r for r in StorageOverview(home).collect()['directories']}
   for rel in ('rosdemo_jetson_ws/logs','.ros/log'):
    self.assertTrue(rows[rel]['complete']);self.assertEqual(rows[rel]['files_counted'],1);self.assertTrue((home/rel/'run.log').exists())
 def test_no_symlink_traversal_or_deletion(self):
  with tempfile.TemporaryDirectory() as d:
   home=Path(d);folder=home/'rosdemo_photos';folder.mkdir();p=folder/'sample';p.write_bytes(b'a'*1024)
   (folder/'outside').symlink_to('/proc',target_is_directory=True)
   service=StorageOverview(home);report=service.collect();row=next(r for r in report['directories'] if r['directory']=='rosdemo_photos')
   self.assertEqual(row['files_counted'],1);self.assertTrue(row['complete']);self.assertFalse(report['deletion_supported']);self.assertTrue(p.exists());self.assertEqual(report['checked_unix_s'],service.collect()['checked_unix_s'])
if __name__=='__main__':unittest.main()
