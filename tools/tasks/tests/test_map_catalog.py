import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from map_catalog import MapCatalog
class CatalogTests(unittest.TestCase):
 def setup_map(self,root):
  d=root/'session';d.mkdir();p=d/'map'
  for ext in ('.yaml','.posegraph','.data'):Path(str(p)+ext).write_text('test')
  Path(str(p)+'.pgm').write_bytes(b'P5\n2 2\n255\n'+bytes([0,254,205,254]))
  (d/'latest_saved.json').write_text(json.dumps(dict(map_prefix=str(p),mode='rectangle',rectangle=[0,6,-9,1],mapping_complete=False,return_state='SUCCEEDED')))
  return d
 def test_list_preview_and_pose(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);self.setup_map(root);c=MapCatalog(root);r=c.entries()[0]
   self.assertTrue(r['returned']);self.assertFalse(r['complete']);self.assertTrue(c.preview(r['id']).startswith(b'\x89PNG'))
   self.assertEqual(c.selection(dict(map_id=r['id'],pose_confirmed=True,initial_pose=[1,2,.3]))[1],[1,2,.3])
   for pose in ([0,0,float('nan')],[True,0,0],[]):
    with self.assertRaises(ValueError):c.selection(dict(map_id=r['id'],pose_confirmed=True,initial_pose=pose))
   with self.assertRaises(ValueError):c.selection(dict(map_id=r['id'],initial_pose=[0,0,0]))
   with self.assertRaises(ValueError):c.resolve('../../etc/passwd')
 def test_missing_and_external_files(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);d=self.setup_map(root);(d/'map.data').unlink();c=MapCatalog(root)
   self.assertFalse(c.entries()[0]['available'])
   with self.assertRaises(ValueError):c.resolve(c.entries()[0]['id'])
   (d/'latest_saved.json').write_text(json.dumps({'map_prefix':'/etc/passwd'}));self.assertEqual(c.entries(),[])
if __name__=='__main__':unittest.main()
