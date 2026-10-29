"""Pinned YOLO11n ONNX -> local TensorRT inference, no torch dependency."""
import ctypes as C
import json

from pathlib import Path
import cv2,numpy as np,tensorrt as trt
CLASS_NAMES=json.loads((Path(__file__).with_name('class_names.json')).read_text())
class Detector:
 def __init__(self,path):
  self.cuda=C.CDLL('/usr/local/cuda/lib64/libcudart.so');self.cuda.cudaMalloc.argtypes=[C.POINTER(C.c_void_p),C.c_size_t];self.cuda.cudaMemcpy.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t,C.c_int];self.cuda.cudaFree.argtypes=[C.c_void_p];self.cuda.cudaStreamCreate.argtypes=[C.POINTER(C.c_void_p)];self.cuda.cudaStreamSynchronize.argtypes=[C.c_void_p];self.cuda.cudaStreamDestroy.argtypes=[C.c_void_p]
  self.logger=trt.Logger(trt.Logger.WARNING);self.runtime=trt.Runtime(self.logger);self.engine=self.runtime.deserialize_cuda_engine(Path(path).read_bytes())
  if self.engine is None:raise RuntimeError('Cannot load engine')
  self.ctx=self.engine.create_execution_context();self.buffers={};self.stream=C.c_void_p();self.check(self.cuda.cudaStreamCreate(C.byref(self.stream)))
  self.ctx.set_input_shape('images',(1,3,640,640))
  for i in range(self.engine.num_io_tensors):
   name=self.engine.get_tensor_name(i);shape=tuple(self.ctx.get_tensor_shape(name))
   if any(v<0 for v in shape):raise ValueError('Only static image engines supported')
   a=np.empty(shape,dtype=trt.nptype(self.engine.get_tensor_dtype(name)));ptr=C.c_void_p();self.check(self.cuda.cudaMalloc(C.byref(ptr),a.nbytes));self.buffers[name]=(a,ptr);self.ctx.set_tensor_address(name,ptr.value)
   if self.engine.get_tensor_mode(name)==trt.TensorIOMode.INPUT:self.input=name
   else:self.output=name
  assert self.buffers[self.input][0].shape==(1,3,640,640)
  assert self.buffers[self.output][0].shape==(1,84,8400)
 @staticmethod
 def check(code):
  if code:raise RuntimeError(f'CUDA error {code}')
 def detect(self,rgb,conf=.35):
  h,w=rgb.shape[:2];scale=min(640/w,640/h);nw,nh=round(w*scale),round(h*scale);left=(640-nw)//2;top=(640-nh)//2
  image=np.full((640,640,3),114,np.uint8);image[top:top+nh,left:left+nw]=cv2.resize(rgb,(nw,nh));inp,ptr=self.buffers[self.input];inp[:]=image.transpose(2,0,1)[None]/255.
  self.check(self.cuda.cudaMemcpy(ptr,C.c_void_p(inp.ctypes.data),inp.nbytes,1))
  if not self.ctx.execute_async_v3(self.stream.value):raise RuntimeError('TensorRT execution failed')
  self.check(self.cuda.cudaStreamSynchronize(self.stream));out,op=self.buffers[self.output];self.check(self.cuda.cudaMemcpy(C.c_void_p(out.ctypes.data),op,out.nbytes,2))
  p=out[0].T;cls=p[:,4:].argmax(1);scores=p[np.arange(len(p)),cls+4];keep=np.isfinite(scores)&(scores>=conf);p=p[keep];cls=cls[keep];scores=scores[keep]
  boxes=[]
  for row in p:
   x,y,bw,bh=row[:4];x0=max(0.,min(w,(x-bw/2-left)/scale));y0=max(0.,min(h,(y-bh/2-top)/scale));x1=max(0.,min(w,(x+bw/2-left)/scale));y1=max(0.,min(h,(y+bh/2-top)/scale));boxes.append([float(x0),float(y0),float(x1-x0),float(y1-y0)])
  result=[]
  for k in set(cls.tolist()):
   ids=np.flatnonzero(cls==k);b=[boxes[i] for i in ids];s=[float(scores[i]) for i in ids]
   for j in np.asarray(cv2.dnn.NMSBoxes(b,s,conf,.45)).reshape(-1):
    i=int(ids[j]);x,y,bw,bh=boxes[i]
    if bw<=0 or bh<=0:continue
    result.append({'class_id':int(k),'label':CLASS_NAMES[int(k)],'confidence':float(scores[i]),'box_xyxy':[round(x),round(y),round(x+bw),round(y+bh)]})
  return result
 def close(self):
  for _,p in self.buffers.values():self.cuda.cudaFree(p)
  self.buffers={};self.cuda.cudaStreamDestroy(self.stream)

def attach_depth(detections,depth):
 for obj in detections:
  x0,y0,x1,y1=obj['box_xyxy'];cx=(x0+x1)/2;cy=(y0+y1)/2;hw=(x1-x0)*.2;hh=(y1-y0)*.2
  roi=depth[max(0,int(cy-hh)):min(depth.shape[0],int(cy+hh)+1),max(0,int(cx-hw)):min(depth.shape[1],int(cx+hw)+1)]
  valid=roi[(roi>=100)&(roi<=10000)];fraction=float(len(valid)/roi.size) if roi.size else 0
  obj.update(depth_valid_fraction=fraction,depth_z_m=None,depth_spread_m=None)
  if valid.size>=10 and fraction>=.5:
   p10,median,p90=np.percentile(valid,[10,50,90]);obj['depth_spread_m']=float((p90-p10)/1000)
   if (p90-p10)<=max(150,median*.2):obj['depth_z_m']=float(median/1000)
 return detections

def annotate(rgb,objects):
 a=rgb.copy()
 for d in objects:
  x0,y0,x1,y1=d['box_xyxy'];cv2.rectangle(a,(x0,y0),(x1,y1),(0,255,0),2);z=d.get('depth_z_m');label=f"{d['label']} {d['confidence']:.2f}"+(f' Z={z:.2f}m' if z is not None else ' depth unavailable')
  cv2.putText(a,label,(max(0,x0),max(15,y0-6)),cv2.FONT_HERSHEY_SIMPLEX,.45,(0,255,0),1)
 return a
