"""Written only; no speaker or recording process is started."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.announcements import Queue

class Lifecycle(unittest.TestCase):
 def test_terminal_event_replaces_unspoken_activity_of_same_task(self):
  q=Queue();now=q.started+1
  def event(sequence,task,state,code):
   return {'sequence':sequence,'unix_s':now,'task_id':task,'code':code,
           'announcement':{'text':state,'task_state':state,'expires_unix_s':now+90}}
  q.receive([event(1,'a','searching','searching'),event(2,'b','searching','progress')],now)
  rows=q.receive([event(3,'a','finished','completed')],now)
  self.assertEqual([r['sequence'] for r in rows],[2,3])
  self.assertIsNone(q.pop(recording=True,now=now))
  self.assertEqual(len(q.pending),2)

 def test_activity_burst_keeps_urgent_and_terminal_in_bounded_queue(self):
  q=Queue();now=q.started+1
  def event(sequence,task,state,priority='normal'):
   return {'sequence':sequence,'unix_s':now,'task_id':task,'code':'activity',
           'announcement':{'text':state,'task_state':state,'priority':priority,'expires_unix_s':now+90}}
  # Distinct task IDs deliberately prevent the normal per-task coalescing.
  rows=[event(1,'fault','searching','urgent'),event(2,'finished','finished')]
  rows.extend(event(i,f'other-{i}','searching') for i in range(3,18))
  q.receive(rows,now)
  self.assertEqual(len(q.pending),10)
  self.assertIn(1,[r['sequence'] for r in q.pending])
  self.assertIn(2,[r['sequence'] for r in q.pending])
  self.assertEqual(q.pop(now=now)['sequence'],1)

 def test_all_urgent_burst_remains_bounded_and_keeps_newest(self):
  q=Queue();now=q.started+1
  rows=[{'sequence':i,'unix_s':now,'task_id':str(i),'code':'fault',
         'announcement':{'text':'fault','task_state':'searching','priority':'urgent','expires_unix_s':now+90}} for i in range(1,13)]
  q.receive(rows,now)
  self.assertEqual([r['sequence'] for r in q.pending],list(range(3,13)))

 def test_corrupt_legacy_entries_do_not_poison_queue(self):
  q=Queue();now=q.started+1
  rows=[{'sequence':1,'unix_s':now},
        {'sequence':2,'unix_s':now,'announcement':None},
        {'sequence':3,'unix_s':10**1000,'announcement':{'expires_unix_s':now+90}},
        {'sequence':4,'unix_s':now,'task_id':'a','code':'progress',
         'announcement':{'text':'valid','task_state':'mapping','expires_unix_s':now+90}}]
  self.assertEqual([row['sequence'] for row in q.receive(rows,now)],[4])
  self.assertEqual(q.pop(now=now)['sequence'],4)
  self.assertEqual(q.pending,[])

 def test_expired_terminal_invalidates_progress_and_rejects_late_activity(self):
  q=Queue();now=q.started+1
  def event(seq,state,expiry):
   return {'sequence':seq,'unix_s':now,'task_id':'a','code':'progress',
           'announcement':{'task_state':state,'expires_unix_s':expiry}}
  q.receive([event(1,'mapping',now+90)],now)
  q.receive([event(2,'finished',now-1),event(3,'mapping',now+90)],now)
  self.assertEqual(q.pending,[])
  self.assertTrue(q.superseded_by_terminal(event(1,'mapping',now+90)))

if __name__=='__main__':unittest.main()
