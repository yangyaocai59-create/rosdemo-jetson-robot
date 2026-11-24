import json,os,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.config_audit import compare_receipt,digest,installed_resources
from framework.storage_audit import inventory

class MaintenanceAudit(unittest.TestCase):
    def test_receipt_detects_edits_missing_files_and_bad_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'input.yaml';p.write_text('before')
            receipt={'file_sha256':{'input.yaml':digest(p)}}
            self.assertEqual(compare_receipt(root,receipt)['status'],'disk_inputs_unchanged')
            p.write_text('after')
            self.assertEqual(compare_receipt(root,receipt)['files'][0]['status'],'changed')
            p.unlink()
            self.assertEqual(compare_receipt(root,receipt)['files'][0]['status'],'unreadable')
            receipt['file_sha256']={'../outside':'hash'}
            self.assertEqual(compare_receipt(root,receipt)['files'][0]['status'],'outside_workspace')
            self.assertEqual(compare_receipt(root,[])['status'],'invalid_receipt')
            self.assertEqual(compare_receipt(root,{'file_sha256':{}})['status'],'incomplete')
    def test_installed_comparison_and_symlink_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'src/rosdemo_description/urdf/rosdemo.urdf.xacro'
            source.parent.mkdir(parents=True);source.write_text('new')
            target=root/'install/rosdemo_description/share/rosdemo_description/urdf/rosdemo.urdf.xacro'
            target.parent.mkdir(parents=True);target.write_text('old')
            self.assertEqual(installed_resources(root)['files'][0]['status'],'different')
            target.unlink();target.symlink_to(source)
            row=installed_resources(root)['files'][0]
            self.assertEqual(row['status'],'same');self.assertTrue(row['same_file'])
    def test_storage_does_not_follow_links_or_read_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);data=root/'old.log';data.write_bytes(b'secret')
            os.utime(data,(0,0));(root/'cycle').symlink_to(root,target_is_directory=True)
            result=inventory(root,now=31*86400)
            self.assertEqual(result['regular_files'],1)
            self.assertEqual(result['logical_bytes'],6)
            self.assertEqual(result['older_than_30_days_bytes'],6)
            self.assertEqual(result['symlinks_skipped'],1)
            self.assertFalse(result['deletion_permitted'])
            self.assertNotIn('secret',json.dumps(result));self.assertEqual(data.read_bytes(),b'secret')
    def test_inventory_limit_and_missing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i in range(3):(root/str(i)).write_text('a')
            self.assertTrue(inventory(root,max_entries=1)['truncated'])
            self.assertEqual(inventory(root/'missing')['status'],'missing')
            (root/'link').symlink_to(root,target_is_directory=True)
            self.assertEqual(inventory(root/'link')['status'],'symlink_root_skipped')

if __name__=='__main__':unittest.main()
