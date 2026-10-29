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
    req=urllib.request.Request(url+'/api/v1/status',headers=headers)
    self.assertIsNone(json.load(urllib.request.urlopen(req))['current'])
    req=urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=b'{"task":"find_bottle","request_id":"test-test"}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,400)
    self.assertFalse((Path(directory)/'manager.json').exists())
    headers['Origin']='http://other.invalid'
    req=urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=b'{}')
    with self.assertRaises(urllib.error.HTTPError) as c:urllib.request.urlopen(req)
    self.assertEqual(c.exception.code,403)
   finally:proc.terminate();proc.wait(timeout=12);proc.stderr.close()
if __name__=='__main__':unittest.main()
