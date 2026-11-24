"""Written only; awaiting authorized validation."""
import hashlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.evidence import file_records,environment_fingerprint,fingerprint

class Evidence(unittest.TestCase):
 def test_mapping_and_speech_sources_are_in_fingerprint(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   names=['src/rosdemo_auto_mapping/rosdemo_auto_mapping/stop_evidence.py',
          'src/rosdemo_auto_mapping/config/room.yaml','tools/voice/tts.py',
          'tools/voice/tts_config.json','tools/voice/MODEL_SOURCE.md',
          'src/rosdemo_task_interfaces/action/RobotTask.action']
   for name in names:
    path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('sample')
   with patch('framework.evidence.ROOT',root),patch('framework.evidence.subprocess.check_output',side_effect=OSError):
    result=fingerprint()
   self.assertTrue(all(name in result['file_sha256'] for name in names))
   self.assertIn('not proof',result['source_scope'])
 def test_skill_adapter_selection_and_source_are_recorded(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'tools/skills';folder.mkdir(parents=True)
   (folder/'search_adapter.py').write_text('candidate')
   with patch('framework.evidence.ROOT',root),patch('framework.evidence.subprocess.check_output',side_effect=OSError),patch.dict('os.environ',{'ROSDEMO_SEARCH_SKILLS_ADAPTER':'legacy'}):
    receipt=fingerprint()
   self.assertEqual(receipt['search_skill_adapter'],'legacy')
   self.assertIn('tools/skills/search_adapter.py',receipt['file_sha256'])
 def test_camera_helpers_and_transport_changes_are_in_task_receipt(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);camera=root/'tools/camera';camera.mkdir(parents=True)
   names=['capture_validation.py','search_cleanup.py','image_validation.py','transport.sh','fastdds_vision_shm.xml']
   for name in names:(camera/name).write_text('before')
   with patch('framework.evidence.ROOT',root),patch('framework.evidence.subprocess.check_output',side_effect=OSError):
    before=fingerprint()['file_sha256']
    (camera/'search_cleanup.py').write_text('after')
    after=fingerprint()['file_sha256']
   self.assertTrue(all('tools/camera/'+n in before for n in names))
   self.assertNotEqual(before['tools/camera/search_cleanup.py'],after['tools/camera/search_cleanup.py'])
 def test_missing_file_is_explicit_and_changes_are_visible(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'config').write_bytes(b'first')
   files,errors=file_records(root,['config','missing'])
   self.assertEqual(files['config'],hashlib.sha256(b'first').hexdigest())
   self.assertEqual(errors['missing'],'FileNotFoundError')
   (root/'config').write_bytes(b'second')
   self.assertNotEqual(file_records(root,['config'])[0]['config'],files['config'])
 def test_selected_bundle_is_not_loaded_map_evidence(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   for name in ('environment.json','manifest.json','home.json','localization.yaml'):(folder/name).write_text('{}')
   result=environment_fingerprint(root)
   self.assertEqual(result['status'],'complete');self.assertFalse(result['loaded_in_runtime_verified'])
   (folder.parent/'active.txt').write_text(d)
   self.assertEqual(environment_fingerprint(root)['status'],'invalid_bundle_path')
 def test_file_records_rejects_escape_and_external_symlink(self):
  with tempfile.TemporaryDirectory() as d:
   outer=Path(d);root=outer/'workspace';root.mkdir()
   (outer/'secret').write_text('private')
   (root/'external').symlink_to(outer/'secret')
   files,errors=file_records(root,['../secret',str(outer/'secret'),'external'])
   self.assertEqual(files,{})
   self.assertEqual(errors['../secret'],'InvalidPath')
   self.assertEqual(errors[str(outer/'secret')],'InvalidPath')
   self.assertEqual(errors['external'],'PathOutsideRoot')
 def test_modified_file_during_read_is_not_reported_as_fingerprint(self):
  import os
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'config').write_text('contents')
   real_fstat=os.fstat;calls=[]
   def changed_stat(fd):
    value=real_fstat(fd);calls.append(1)
    if len(calls)==1:return value
    return SimpleNamespace(st_dev=value.st_dev,st_ino=value.st_ino,st_size=value.st_size,
                           st_mtime_ns=value.st_mtime_ns+1,st_ctime_ns=value.st_ctime_ns)
   with patch('framework.evidence.os.fstat',side_effect=changed_stat):
    files,errors=file_records(root,['config'])
   self.assertEqual(files,{})
   self.assertEqual(errors['config'],'ChangedDuringRead')
 def test_invalid_adapter_does_not_disclose_environment_value(self):
  with tempfile.TemporaryDirectory() as d:
   secret='private_access_credential'
   with patch('framework.evidence.ROOT',Path(d)),patch('framework.evidence.subprocess.check_output',side_effect=OSError),patch.dict('os.environ',{'ROSDEMO_SEARCH_SKILLS_ADAPTER':secret}):
    receipt=fingerprint()
   self.assertEqual(receipt['search_skill_adapter'],'invalid_value_redacted')
   self.assertNotIn(secret,str(receipt))
   self.assertIn('child process',receipt['policy_scope'])
 def test_repository_head_not_attributed_to_parent_repository(self):
  with tempfile.TemporaryDirectory() as d:
   parent=Path(d);root=parent/'workspace';root.mkdir()
   with patch('framework.evidence.ROOT',root),patch('framework.evidence.subprocess.check_output',return_value=str(parent)):
    receipt=fingerprint()
   self.assertIsNone(receipt['git_commit']);self.assertIsNone(receipt['working_tree_dirty'])
 def test_corrupt_bundle_pointer_reports_unavailable(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments';folder.mkdir()
   (folder/'active.txt').write_bytes(b'\xff')
   result=environment_fingerprint(root)
   self.assertEqual(result['status'],'unavailable')
   self.assertEqual(result['error_type'],'UnicodeDecodeError')

if __name__=='__main__':unittest.main()
