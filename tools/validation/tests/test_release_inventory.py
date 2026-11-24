import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path


path = Path(__file__).resolve().parents[1] / 'release_inventory.py'
spec = importlib.util.spec_from_file_location('release_inventory', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ReleaseInventoryTest(unittest.TestCase):
    def test_untracked_source_is_hashed_and_secrets_and_symlinks_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            subprocess.run(['git', '-C', str(root), 'config', 'user.email', 'test@example.invalid'], check=True)
            subprocess.run(['git', '-C', str(root), 'config', 'user.name', 'Test'], check=True)
            (root / 'README.md').write_text('baseline')
            subprocess.run(['git', '-C', str(root), 'add', 'README.md'], check=True)
            subprocess.run(['git', '-C', str(root), 'commit', '-qm', 'baseline'], check=True)
            (root / 'tools').mkdir()
            (root / 'tools' / 'new.py').write_text('print(42)\n')
            (root / 'tools' / '.env').write_text('PASSWORD=not-for-report')
            (root / 'tools' / 'model.onnx').write_text('not source')
            (root / 'tools' / 'link.py').symlink_to('/etc/passwd')
            result = module.collect(root)
            self.assertTrue(result['working_tree_dirty'])
            self.assertIn('tools/new.py', result['files'])
            self.assertNotIn('tools/.env', result['files'])
            self.assertNotIn('tools/model.onnx', result['files'])
            self.assertEqual(result['file_read_errors']['tools/link.py'], 'symlink_or_outside_root')
            self.assertNotIn('not-for-report', str(result))
            self.assertFalse(result['runtime_loaded_verified'])
            self.assertFalse(result['motion_submitted'])


if __name__ == '__main__':
    unittest.main()


def test_real_action_core_is_not_treated_as_crash_dump():
    """The root ignore used to silently omit the bridge's untracked core.py."""
    import subprocess
    root = Path(__file__).resolve().parents[3]
    path = 'src/rosdemo_skill_bridge/rosdemo_skill_bridge/core.py'
    result = subprocess.run(['git', '-C', str(root), 'check-ignore', '--no-index', path],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
    assert result.returncode == 1, 'actual Action source must not be ignored as core.*'


def test_ament_package_markers_are_part_of_buildable_snapshot():
    assert module._eligible('src/rosdemo_motion_guard/resource/rosdemo_motion_guard')
    assert module._eligible('src/rosdemo_skill_bridge/resource/rosdemo_skill_bridge')
    assert not module._eligible('src/rosdemo_motion_guard/resource/access_token')
    assert not module._eligible('src/rosdemo_motion_guard/resource/unrelated_secret')


def test_vendored_license_and_notices_are_not_dropped():
    for name in ('LICENSE','COPYING','NOTICE','src/sllidar_ros2/LICENSE'):
        assert module._eligible(name)
    assert not module._eligible('src/vendor/not_a_license_secret')


def test_colcon_ignore_markers_are_preserved_in_the_build_snapshot():
    for marker in ('COLCON_IGNORE','AMENT_IGNORE','CATKIN_IGNORE'):
        assert module._eligible('src/ignored/'+marker)
