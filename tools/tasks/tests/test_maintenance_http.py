import json,socket,subprocess,sys,tempfile,time,unittest,urllib.request,urllib.error
from pathlib import Path
class MaintenanceHTTP(unittest.TestCase):
 def test_corrupt_record_keeps_readonly_web_and_blocks_mutations(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);raw='{incomplete';(root/'manager.json').write_text(raw)
   with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
   proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'server.py'),'--host','127.0.0.1','--port',str(port),'--state-dir',d],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
   try:
    url=f'http://127.0.0.1:{port}'
    for _ in range(60):
     try:urllib.request.urlopen(url,timeout=.2).close();break
     except OSError:time.sleep(.05)
    key=(root/'access_token').read_text();headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}
    def request(path,data=None):return urllib.request.urlopen(urllib.request.Request(url+'/api/v1/'+path,headers=headers,data=data),timeout=3)
    with request('status') as f:self.assertTrue(json.load(f)['maintenance_required'])
    with request('runtime') as f:self.assertEqual(json.load(f)['components'],{})
    for path,payload in [('runtime/mode',{'mode':'search'}),('tasks',{'task':'find_bottle','allow_motion':True,'request_id':'maintenance-test'}),('acknowledge-stop',{})]:
     with self.assertRaises(urllib.error.HTTPError) as caught:request(path,json.dumps(payload).encode())
     self.assertEqual(caught.exception.code,409)
    self.assertEqual((root/'manager.json').read_text(),raw)
   finally:proc.terminate();proc.wait(timeout=12);proc.stderr.close()
if __name__=='__main__':unittest.main()
