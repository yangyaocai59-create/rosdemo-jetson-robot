import json,sys,tempfile,unittest,signal,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict
class Process:
 def __init__(self):self.code=None;self.signals=[]
 def poll(self):return self.code
 def send_signal(self,sig):self.signals.append(sig)
class ManagerTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.calls=[];self.p=Process()
  def spawn(*a,**k):self.calls.append((a,k));return self.p
  self.m=Manager(self.root/'state',self.root/'photos',self.root/'entry.sh',spawn)
  self.addCleanup(lambda:self.m.log.close() if self.m.log else None)
 def start(self,key='request-123'):return self.m.start({'task':'find_bottle','allow_motion':True,'request_id':key})
 def finish(self,**kw):
  p=Path(self.m.current['directory']);p.mkdir();(p/'result.json').write_text(json.dumps(dict(error=None,returned=True,stopped_verified=True,photo=None,**kw)));self.p.code=0;self.m.poll()
 def test_no_motion_on_construct_or_read(self):self.m.status();self.assertEqual(self.calls,[])
 def test_shutdown_rejects_new_task_before_preflight_or_spawn(self):
  self.m.preflight=lambda _:self.fail('shutdown must not start preparation')
  self.m.shutdown()
  with self.assertRaises(Conflict):self.start()
  self.assertEqual(self.calls,[])
  self.m.status() # Read-only status remains available.
 def test_shutdown_closes_admission_before_cancelling(self):
  task=self.start()
  def cancel_signal(sig):
   self.assertTrue(self.m.closing)
   with self.assertRaises(Conflict):self.start('new-request')
   self.p.code=1
  self.p.send_signal=cancel_signal
  self.m.shutdown()
  self.assertIsNone(self.m.process)
  self.assertFalse(self.m.current['result']['stopped_verified'])
 def test_requires_explicit_command_and_allow_motion(self):
  for d in ({'task':'find_bottle','request_id':'request-x'}, {'task':'shell','allow_motion':True,'request_id':'request-x'}):
   with self.assertRaises(ValueError):self.m.start(d)
  self.assertFalse(self.calls)
 def test_duplicate_and_busy(self):
  a=self.start();self.assertEqual(a['id'],self.start()['id']);self.assertEqual(len(self.calls),1)
  with self.assertRaises(Conflict):self.start('request-456')
 def test_cancel_only_owned_task_and_waits_for_result(self):
  a=self.start()
  with self.assertRaises(Conflict):self.m.cancel('wrong')
  self.m.cancel(a['id']);self.m.cancel(a['id']);self.assertEqual(self.p.signals,[signal.SIGINT]);self.assertEqual(self.m.current['state'],'cancelling')
 def test_exit_without_result_is_not_stop_success(self):
  self.start();self.p.code=1;self.m.poll();self.assertFalse(self.m.current['result']['stopped_verified'])
  with self.assertRaises(Conflict):self.start('request-456')
 def test_success_and_state_events(self):
  self.start();p=Path(self.m.current['directory']);p.mkdir();(p/'status.json').write_text(json.dumps({'state':'observing','message':'观察','updated_unix_s':time.time()}));self.m.poll()
  self.assertEqual(self.m.event_list(1)[0]['code'],'observing')
  (p/'result.json').write_text(json.dumps({'error':None,'returned':True,'stopped_verified':True,'photo':{'saved':str(p/'bottle')},'perception_result':{'target_confirmed':True,'map_position_confirmed':True}}));self.p.code=0;self.m.poll();self.assertEqual(self.m.current['outcome']['code'],'success')
 def test_restart_does_not_resume(self):
  self.start();other=Manager(self.root/'state',self.root/'photos',self.root/'entry.sh',lambda *a,**kw:self.fail('must not spawn'))
  self.assertEqual(other.status()['current']['state'],'interrupted')
  with self.assertRaises(Conflict):other.start({'task':'find_bottle','allow_motion':True,'request_id':'new-request'})
 def test_photo_outside_root_refused(self):
  self.m.current={'result':{'photo':{'saved':'/etc'}}}
  with self.assertRaises(ValueError):self.m.photo()
 def test_photo_supports_visual_evidence_jpeg_and_legacy_png(self):
  directory=self.m.photos/'evidence';directory.mkdir()
  self.m.current={'result':{'photo':{'saved':str(directory),'capture_mode':'visual_evidence'}}}
  self.assertEqual(self.m.photo(),directory/'detected.jpg')
  self.m.current['result']['photo'].pop('capture_mode')
  self.assertEqual(self.m.photo(),directory/'detected.png')
  self.m.current['result']['photo']={'saved':'/etc','capture_mode':'visual_evidence'}
  with self.assertRaises(ValueError):self.m.photo()
 def test_feedback_freshness_progress_and_recovery(self):
  self.start();p=Path(self.m.current['directory']);p.mkdir()
  def write(message,stamp):
   (p/'status.json').write_text(json.dumps({'state':'observing','message':message,'updated_unix_s':stamp}));self.m.poll()
  write('停车观察',time.time());write('居中后观察',time.time());self.assertEqual(self.m.current['message'],'居中后观察')
  self.m.last_progress=time.monotonic()-61;self.m.poll();self.assertEqual(self.m.events[-1]['text'],'居中后观察')
  count=len(self.m.events);self.m.poll();self.assertEqual(len(self.m.events),count)
  self.m.current['started_unix_s']=time.time()-20
  write('不应播报的过期内容',time.time()-100);self.assertTrue(self.m.status()['status_stale']);self.assertEqual(self.m.events[-1]['code'],'status_stale')
  count=len(self.m.events);self.m.poll();self.assertEqual(len(self.m.events),count)
  write('数据恢复',time.time());self.assertFalse(self.m.status()['status_stale']);self.assertEqual(self.m.current['message'],'数据恢复')
  write('未来时间不能有效',time.time()+100);self.assertTrue(self.m.status()['status_stale'])
 def test_active_power_is_from_fresh_task_progress_only(self):
  self.start();p=Path(self.m.current['directory']);p.mkdir()
  status={'state':'observing','message':'观察','updated_unix_s':time.time(),
          'motor_bus':{'received_unix_s':time.time(),'values':{'state':'3','flags':'7','motor_bus_mv':'10800'}}}
  (p/'status.json').write_text(json.dumps(status));self.m.poll()
  self.assertEqual(self.m.status()['current']['power']['status'],'reported_low')
  status['motor_bus']['received_unix_s']=time.time()-10
  (p/'status.json').write_text(json.dumps(status));self.m.poll()
  self.assertEqual(self.m.status()['current']['power']['status'],'stale')
 def test_nonzero_exit_cannot_report_success(self):
  self.start();p=Path(self.m.current['directory']);p.mkdir()
  (p/'result.json').write_text(json.dumps(dict(error=None,returned=True,stopped_verified=True,photo={'saved':'example'})))
  self.p.code=1;self.m.poll();self.assertNotEqual(self.m.current['outcome']['code'],'success')
 def test_launch_failure_does_not_mark_running(self):
  self.m.spawn=lambda *a,**kw:(_ for _ in ()).throw(OSError('failed'))
  with self.assertRaises(OSError):self.start()
  self.assertIsNone(self.m.process);self.assertEqual(self.m.current['state'],'interrupted')
  self.assertEqual(self.m.current['launch_state'],'spawn_failed')
  self.assertTrue(self.m.request_status('request-123')['accepted'])
  with self.assertRaises(Conflict):self.start('request-456')
if __name__=='__main__':unittest.main()
