"""Pending validation; no tests executed in this development phase."""
import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from map_catalog import MapCatalog
class Annotations(unittest.TestCase):
 def fixture(self,root):
  folder=root/'maps/session';folder.mkdir(parents=True);p=folder/'map'
  for ext in ('.yaml','.pgm','.posegraph','.data'):Path(str(p)+ext).write_text('unchanged')
  (folder/'latest_saved.json').write_text(json.dumps({'map_prefix':str(p)}))
  return MapCatalog(root/'maps',root/'state/labels.json'),p
 def test_labels_do_not_change_map_files(self):
  with tempfile.TemporaryDirectory() as d:
   c,p=self.fixture(Path(d));row=c.entries()[0]
   c.annotate({'map_id':row['id'],'label':'客厅','note':'南侧有玻璃','favorite':True})
   updated=c.entries()[0];self.assertEqual(updated['label'],'客厅');self.assertTrue(updated['favorite']);self.assertEqual(updated['map_prefix'],str(p));self.assertEqual(Path(str(p)+'.pgm').read_text(),'unchanged')
   with self.assertRaises(ValueError):c.annotate({'map_id':row['id'],'label':'bad','map_prefix':'/tmp/other'})
 def test_corrupt_labels_are_not_overwritten(self):
  with tempfile.TemporaryDirectory() as d:
   c,p=self.fixture(Path(d));row=c.entries()[0];c.annotations.parent.mkdir();c.annotations.write_text('{broken')
   with self.assertRaises(ValueError):c.annotate({'map_id':row['id'],'label':'new'})
   self.assertEqual(c.annotations.read_text(),'{broken')
if __name__=='__main__':unittest.main()
