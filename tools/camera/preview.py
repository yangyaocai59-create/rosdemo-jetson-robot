#!/usr/bin/env python3
"""Read-only, bounded-rate RGB/depth preview. No control endpoints or file writes."""
import threading,time,json,os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import cv2,numpy as np,rclpy
from sensor_msgs.msg import Image,CompressedImage
from rclpy.qos import qos_profile_sensor_data
from preview_cache import PreviewCache,frame_key
from image_validation import image_error
frames={};lock=threading.Lock();clients=0
cache=PreviewCache()

def render(snap,now):
 panels=[]
 for key in ['color','depth']:
  t,m=snap.get(key,(0,None));age=now-t
  if m is None or age>2:
   a=np.zeros((480,640,3),np.uint8);cv2.putText(a,'WAITING / STALE '+key,(20,80),0,1,(0,0,255),2)
  elif key=='color':
   if isinstance(m,CompressedImage):
    a=cv2.imdecode(np.frombuffer(m.data,np.uint8),cv2.IMREAD_COLOR)
    if a is None:
     a=np.zeros((480,640,3),np.uint8);cv2.putText(a,'INVALID JPEG',(20,80),0,1,(0,0,255),2)
   else:
    a=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3);a=cv2.cvtColor(a,cv2.COLOR_RGB2BGR)
  else:
   d=np.frombuffer(m.data,'>u2' if m.is_bigendian else '<u2').reshape(m.height,m.step//2)[:,:m.width];a=cv2.applyColorMap(np.clip(d/5000*255,0,255).astype(np.uint8),cv2.COLORMAP_TURBO);a[d==0]=0
  panels.append(cv2.resize(a,(640,480)))
 ok,jpg=cv2.imencode('.jpg',np.hstack(panels),[cv2.IMWRITE_JPEG_QUALITY,70])
 return jpg.tobytes() if ok else None

def source_age(m):
 return (n.get_clock().now().nanoseconds-m.header.stamp.sec*1000000000-m.header.stamp.nanosec)/1e9

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  global clients
  if self.path=='/':
   data=b'''<html><meta charset="utf-8"><title>D455 preview</title><body style="background:#222;color:white;font-family:sans-serif"><h2>D455: color | aligned depth</h2><p>Read-only preview: up to 5 FPS; detection overlay up to 3 FPS. Preview FPS is not recognition FPS. Depth colors: 0-5 m; black means invalid. Not a precision measurement.</p><img src="/stream"><p id="status"></p><script>setInterval(()=>fetch('/status').then(r=>r.json()).then(x=>document.getElementById('status').textContent=JSON.stringify(x)).catch(()=>document.getElementById('status').textContent='DISCONNECTED'),1000)</script></body></html>'''
   self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
  if self.path=='/status':
   with lock:
    snap=dict(frames);viewer_count=clients
   d={k:round(time.monotonic()-v[0],2) for k,v in snap.items()}
   ages={k:round(source_age(v[1]),3) for k,v in snap.items()}
   data=json.dumps({'frame_age_s':d,'source_age_s':ages,'clients':viewer_count,'jpeg_encodes':cache.encodes,'motion_control':False}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data);return
  if self.path!='/stream':self.send_error(404);return
  with lock:
   if clients>=2:self.send_error(429,'Too many preview clients');return
   clients+=1
  try:
   self.connection.settimeout(3)
   self.send_response(200);self.send_header('Content-Type','multipart/x-mixed-replace; boundary=frame');self.send_header('Cache-Control','no-store');self.end_headers()
   while rclpy.ok():
    with lock:snap=dict(frames)
    # Reject stale source images even if they have just arrived over DDS.
    snap={k:v for k,v in snap.items() if -.1<=source_age(v[1])<=2}
    now=time.monotonic()
    jpg=cache.get(frame_key(snap,now),lambda:render(snap,now))
    if jpg:self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(jpg)).encode()+b'\r\n\r\n'+jpg+b'\r\n')
    time.sleep(.2)
  except OSError:pass
  finally:
   with lock:clients-=1
import signal
signal.signal(signal.SIGINT,signal.default_int_handler)
rclpy.init();n=rclpy.create_node('d455_readonly_preview')
def receive(m,k):
 if isinstance(m,Image) and image_error(m,'rgb8' if k=='color' else '16UC1') is not None:return
 with lock:frames[k]=(time.monotonic(),m)
subs=[]
def update_subscriptions():
 with lock:needed=clients>0
 if needed and not subs:
  for key,topic in [('color',os.environ.get('PREVIEW_COLOR_TOPIC','/camera/d455/color/image_raw')),('depth','/camera/d455/aligned_depth_to_color/image_raw')]:
   message_type=CompressedImage if key=='color' and topic.endswith('/compressed') else Image
   subs.append(n.create_subscription(message_type,topic,lambda m,k=key:receive(m,k),qos_profile_sensor_data))
 elif not needed and subs:
  for sub in subs:n.destroy_subscription(sub)
  subs.clear()
  with lock:frames.clear()
subscription_timer=n.create_timer(.5,update_subscriptions)

server=ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PREVIEW_PORT','8081'))),Handler);server.daemon_threads=True
threading.Thread(target=server.serve_forever,daemon=True).start()
print('Read-only D455 preview: http://JETSON_IP:'+str(server.server_port),flush=True)
try:rclpy.spin(n)
except KeyboardInterrupt:pass
finally:
 signal.signal(signal.SIGINT,signal.SIG_IGN)
 signal.signal(signal.SIGTERM,signal.SIG_IGN)
 server.shutdown();server.server_close();n.destroy_node()
 if rclpy.ok():rclpy.shutdown()
