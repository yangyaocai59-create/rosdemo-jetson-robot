import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.task_metrics import summarize

class Metrics(unittest.TestCase):
 def test_partial_and_failure_are_not_success(self):
  rows=[{'id':'a','state':'finished','task':'map_room','result':{'saved':True,'mapping_complete':False,'returned':True,'stopped_verified':True}},
        {'id':'b','state':'finished','task':'find_object','result':{'returned':False,'stopped_verified':True}}]
  d=summarize(rows)
  self.assertEqual(d['by_outcome'],{'MAP_PARTIAL':1,'RETURN_INCOMPLETE':1})
  self.assertEqual(d['facts']['returned'],{'true':1,'false':1,'unknown':0})
 def test_deduplicate_and_exclude_active(self):
  row={'id':'a','state':'searching'}
  d=summarize([row,row,{'id':'b','state':'finished','result':{'stopped_verified':'true'}}])
  self.assertEqual(d['active_excluded'],1);self.assertEqual(d['terminal_records'],1)
  self.assertEqual(d['facts']['stopped_verified']['unknown'],1)
 def test_manual_ack_does_not_replace_missing_result(self):
  d=summarize([None,{'id':'a','state':'interrupted','operator_stop_ack':True}])
  self.assertEqual(d['invalid_records'],1);self.assertEqual(d['interrupted_records'],1)
  self.assertEqual(d['facts']['stopped_verified']['true'],0)
  self.assertEqual(d['by_outcome']['INVALID_OR_MISSING_RESULT'],1)
 def test_empty_has_no_success_rate(self):
  d=summarize([]);self.assertEqual(d['terminal_records'],0);self.assertNotIn('success_rate',d)

if __name__=='__main__':unittest.main()
