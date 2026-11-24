import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.persistence import write_json,append_json

class Persistence(unittest.TestCase):
 def test_replace_and_append(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';write_json(p,{'n':1});write_json(p,{'n':2})
   self.assertEqual(json.loads(p.read_text()),{'n':2})
   log=Path(d)/'events.jsonl';append_json(log,{'n':1});append_json(log,{'n':2})
   self.assertEqual([json.loads(x)['n'] for x in log.read_text().splitlines()],[1,2])
 def test_failure_before_replace_keeps_previous_record(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';write_json(p,{'old':True})
   with patch('framework.persistence.os.replace',side_effect=OSError('injected')):
    with self.assertRaises(OSError):write_json(p,{'new':True})
   self.assertEqual(json.loads(p.read_text()),{'old':True})
   self.assertEqual(list(Path(d).iterdir()),[p])
 def test_nonfinite_value_is_not_written(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';write_json(p,{'old':True})
   with self.assertRaises(ValueError):write_json(p,{'n':float('nan')})
   self.assertEqual(json.loads(p.read_text()),{'old':True})
 def test_truncated_event_is_preserved_without_swallowing_new_event(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'events.jsonl';p.write_bytes(b'{"unfinished":')
   append_json(p,{'sequence':2})
   lines=p.read_text().splitlines()
   self.assertEqual(lines[0],'{"unfinished":')
   self.assertEqual(json.loads(lines[1]),{'sequence':2})

if __name__=='__main__':unittest.main()
