#!/usr/bin/env python3
"""Read-only, bounded-rate RGB/depth preview. No control endpoints or file writes."""
import threading,time,json,os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import cv2,numpy as np,rclpy
from sensor_msgs.msg import Image
from rclpy.qos import qos_profile_sensor_data
frames={};lock=threading.Lock()
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  if self.path=='/':
   data=b'''<html><meta charset="utf-8"><title>D455 preview</title><body style="background:#222;color:white;font-family:sans-serif"><h2>D455: color | aligned depth</h2><p>Read-only preview, up to 5 FPS. Depth colors: 0-5 m; black means invalid. Not a precision measurement.</p><img src="/stream"><p id="status"></p><script>setInterval(()=>fetch('/status').then(r=>r.json()).then(x=>document.getElementById('status').textContent=JSON.stringify(x)).catch(()=>document.getElementById('status').textContent='DISCONNECTED'),1000)</script></body></html>'''
   self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
  if self.path=='/status':
   with lock:d={k:round(time.monotonic()-v[0],2) for k,v in frames.items()}
   data=json.dumps({'frame_age_s':d,'motion_control':False}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data);return
  if self.path!='/stream':self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type','multipart/x-mixed-replace; boundary=frame');self.send_header('Cache-Control','no-store');self.end_headers()
  try:
   while rclpy.ok():
    with lock:snap=dict(frames)
    panels=[]
    for key in ['color','depth']:
     t,m=snap.get(key,(0,None));age=time.monotonic()-t
     if m is None or age>2:
      a=np.zeros((480,640,3),np.uint8);cv2.putText(a,'WAITING / STALE '+key,(20,80),0,1,(0,0,255),2)
     elif key=='color':
      a=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3);a=cv2.cvtColor(a,cv2.COLOR_RGB2BGR)
     else:
      d=np.frombuffer(m.data,'>u2' if m.is_bigendian else '<u2').reshape(m.height,m.step//2)[:,:m.width];a=cv2.applyColorMap(np.clip(d/5000*255,0,255).astype(np.uint8),cv2.COLORMAP_TURBO);a[d==0]=0
     panels.append(cv2.resize(a,(640,480)))
    ok,jpg=cv2.imencode('.jpg',np.hstack(panels),[cv2.IMWRITE_JPEG_QUALITY,70])
    if ok:self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(jpg)).encode()+b'\r\n\r\n'+jpg.tobytes()+b'\r\n')
    time.sleep(.2)
  except (BrokenPipeError,ConnectionResetError):pass
import signal
signal.signal(signal.SIGINT,signal.default_int_handler)
rclpy.init();n=rclpy.create_node('d455_readonly_preview')
def receive(m,k):
 with lock:frames[k]=(time.monotonic(),m)
subs=[n.create_subscription(Image,(os.environ.get('PREVIEW_COLOR_TOPIC','/camera/d455/color/image_raw') if key=='color' else '/camera/d455/'+topic),lambda m,k=key:receive(m,k),qos_profile_sensor_data) for key,topic in [('color','color/image_raw'),('depth','aligned_depth_to_color/image_raw')]]
server=ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PREVIEW_PORT','8081'))),Handler);server.daemon_threads=True
threading.Thread(target=server.serve_forever,daemon=True).start()
print('Read-only D455 preview: http://JETSON_IP:8081',flush=True)
try:rclpy.spin(n)
except KeyboardInterrupt:pass
finally:server.shutdown();n.destroy_node();rclpy.shutdown()
