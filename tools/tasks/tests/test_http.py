import json,os,socket,subprocess,sys,tempfile,time,unittest,urllib.request,urllib.error
from pathlib import Path
class HTTPTests(unittest.TestCase):
 def test_auth_and_readonly_startup(self):
  with tempfile.TemporaryDirectory() as directory:
   with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
   script=Path(__file__).resolve().parents[1]/'server.py'
   proc=subprocess.Popen([sys.executable,str(script),'--host','127.0.0.1','--port',str(port),'--state-dir',directory],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
   try:
    url=f'http://127.0.0.1:{port}'
    for _ in range(50):
     try:urllib.request.urlopen(url,timeout=.2).close();break
     except OSError:time.sleep(.05)
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(url+'/api/v1/status')
    self.assertEqual(c.exception.code,401)
    token=(Path(directory)/'access_token').read_text();headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
    req=urllib.request.Request(url+'/api/v1/bridge-capabilities',headers=headers)
    capabilities=json.load(urllib.request.urlopen(req))
    self.assertTrue(capabilities['scoped_preparation_cancel']);self.assertTrue(capabilities['start_deadline_monotonic'])
    req=urllib.request.Request(url+'/api/v1/preparation/cancel',headers=headers,data=b'{"request_id":"other-request"}')
    scoped=json.load(urllib.request.urlopen(req));self.assertFalse(scoped['task_preparation_cancel_requested']);self.assertFalse(scoped['runtime_preparation_cancel_requested'])
    req=urllib.request.Request(url+'/api/v1/status',headers=headers)
    self.assertIsNone(json.load(urllib.request.urlopen(req))['current'])
    req=urllib.request.Request(url+'/api/v1/runtime',headers=headers)
    runtime=json.load(urllib.request.urlopen(req));self.assertEqual(runtime['components'],{});self.assertFalse(runtime['motion_submitted'])
    req=urllib.request.Request(url+'/api/v1/diagnostic-report',headers=headers)
    report=json.load(urllib.request.urlopen(req));self.assertFalse(report['motion_submitted']);self.assertNotIn(token,json.dumps(report));self.assertIn('vision',report['sensor_health']);self.assertTrue(report['content_omitted']);self.assertLessEqual(len(json.dumps(report,ensure_ascii=False).encode()),65536)
    req=urllib.request.Request(url+'/api/v1/task-metrics',headers=headers)
    metrics=json.load(urllib.request.urlopen(req));self.assertEqual(metrics['terminal_records'],0);self.assertFalse(metrics['automatic_decisions'])
    # The temporary HTTP service owns no robot process, but a real stack may
    # legitimately be running in another process group during this test.
    expected='external' if runtime['external_processes'] else 'standby'
    self.assertEqual(runtime['readiness']['state'],expected)
    req=urllib.request.Request(url+'/api/v1/runtime/mode',headers=headers,data=b'{"mode":"arbitrary-shell"}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,400)
    req=urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=b'{"task":"find_bottle","request_id":"test-test"}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,400)
    self.assertFalse((Path(directory)/'manager.json').exists())
    req=urllib.request.Request(url+'/api/v1/plan',headers=headers,data=b'{"action":"find_object","target":"apple"}')
    plan=json.load(urllib.request.urlopen(req));self.assertFalse(plan['motion_submitted']);self.assertTrue(plan['requires_confirmation'])
    req=urllib.request.Request(url+'/api/v1/plan',headers=headers,data=b'{"action":"find_object","target":"apple","shell":"reboot"}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,400)
    headers['Origin']='http://other.invalid'
    req=urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=b'{}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,403)
   finally:proc.terminate();proc.wait(timeout=12);proc.stderr.close()
if __name__=='__main__':unittest.main()
