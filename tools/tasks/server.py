#!/usr/bin/env python3
"""Small LAN UI/API; authenticates API commands, exposes no shell interface."""
import argparse,fcntl,json,os,secrets,signal,threading,time,subprocess
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from task_manager import Manager,Conflict
from voice_bridge import VoiceBridge,VoiceBusy

def main():
 p=argparse.ArgumentParser();p.add_argument('--host',default='0.0.0.0');p.add_argument('--port',type=int,default=8083);p.add_argument('--show-url',action='store_true');p.add_argument('--state-dir',type=Path,default=Path.home()/'rosdemo_tasks');a=p.parse_args()
 if a.show_url:
  key=a.state_dir/'access_token'
  if not key.exists():raise SystemExit('请先启动网页服务')
  print(f'http://192.168.43.3:{a.port}/#token={key.read_text().strip()}');return
 a.state_dir.mkdir(parents=True,exist_ok=True)
 lock=(a.state_dir/'server.lock').open('w')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('任务网页已运行')
 keyfile=a.state_dir/'access_token'
 if not keyfile.exists():
  fd=os.open(keyfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
  with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(32))
 token=keyfile.read_text().strip();manager=Manager(a.state_dir,Path.home()/'rosdemo_photos',Path(__file__).resolve().parents[1]/'object_search.sh')
 def readiness(task):
  if task not in ('find_bottle','map_room','resume_search','return_home'):raise ValueError('未知任务')
  try:
   result=subprocess.run(['bash',str(manager.launcher),'preflight','--task',task],capture_output=True,text=True,timeout=10)
   if result.returncode:raise RuntimeError('就绪探针失败，请检查日志或ROS环境')
   return json.loads(result.stdout)
  except (subprocess.TimeoutExpired,ValueError,RuntimeError) as e:return {'ready':False,'issues':[str(e)]}
 manager.preflight=readiness
 page=Path(__file__).with_name('index.html').read_bytes();voice=VoiceBridge()
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def respond(self,code,body,kind='application/json; charset=utf-8'):
   raw=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
   self.send_response(code);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.end_headers()
   try:self.wfile.write(raw)
   except (BrokenPipeError,ConnectionResetError):pass
  def authorized(self):return secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+token)
  def do_GET(self):
   url=urlsplit(self.path)
   if url.path=='/':return self.respond(200,page,'text/html; charset=utf-8')
   if not self.authorized():return self.respond(401,{'error':'需要访问口令，请使用启动终端显示的完整网址'})
   try:
    if url.path=='/api/v1/voice/info':return self.respond(200,voice.info())
    if url.path=='/api/v1/history':return self.respond(200,{'tasks':manager.history()})
    if url.path=='/api/v1/status':return self.respond(200,manager.status())
    if url.path=='/api/v1/events':return self.respond(200,{'events':manager.event_list(int(parse_qs(url.query).get('after',['0'])[0]))})
    if url.path=='/api/v1/photo':return self.respond(200,manager.photo().read_bytes(),'image/png')
    return self.respond(404,{'error':'没有此接口'})
   except FileNotFoundError:return self.respond(404,{'error':'本轮尚无照片'})
   except ValueError as e:return self.respond(400,{'error':str(e)})
  def do_POST(self):
   if not self.authorized():return self.respond(401,{'error':'需要访问口令'})
   origin=self.headers.get('Origin')
   if origin and origin!='http://'+self.headers.get('Host',''):return self.respond(403,{'error':'拒绝跨站请求'})
   try:
    length=int(self.headers.get('Content-Length','0'))
    if not 0<length<=4096:raise ValueError('请求大小无效')
    payload=json.loads(self.rfile.read(length))
    if not isinstance(payload,dict):raise ValueError('请求须为JSON对象')
    if self.path=='/api/v1/voice/listen':return self.respond(200,voice.listen())
    if self.path=='/api/v1/preflight':return self.respond(200,readiness(payload.get('task','find_bottle')))
    if self.path=='/api/v1/tasks':return self.respond(202,manager.start(payload))
    if self.path=='/api/v1/acknowledge-stop':return self.respond(200,manager.acknowledge_stop(payload.get('task_id'),payload.get('stopped_confirmed')))
    if self.path=='/api/v1/cancel':return self.respond(200,manager.cancel(payload.get('task_id')))
    return self.respond(404,{'error':'没有此接口'})
   except (Conflict,VoiceBusy) as e:return self.respond(409,{'error':str(e)})
   except (ValueError,TypeError) as e:return self.respond(400,{'error':str(e)})
   except Exception as e:return self.respond(500,{'error':str(e)})
 server=ThreadingHTTPServer((a.host,a.port),Handler);server.timeout=.5
 running=True
 def stop(*_):
  nonlocal running
  running=False
 signal.signal(signal.SIGINT,stop);signal.signal(signal.SIGTERM,stop)
 print(f'任务网页：http://192.168.43.3:{a.port}/#token={token}',flush=True)
 print('启动网页不会启动相机、底盘或搜索。关闭浏览器不取消任务；Ctrl+C关闭服务会请求取消所属任务。',flush=True)
 try:
  while running:server.handle_request();manager.poll()
 finally:manager.shutdown();server.server_close()
if __name__=='__main__':main()
