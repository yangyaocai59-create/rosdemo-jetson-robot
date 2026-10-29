"""Explicit recording request -> transcript proposal. No Manager/start dependency."""
import json,subprocess,threading
from pathlib import Path
class VoiceBusy(Exception):pass
class VoiceBridge:
 def __init__(self,run=subprocess.run):self.lock=threading.Lock();self.run=run
 def info(self):
  root=Path(__file__).resolve().parents[2]
  config=json.loads((root/'tools/voice/config.json').read_text())
  return {'language':'zh','model':config['model_name'],'record_seconds':config['duration_s'],'early_endpoint':config.get('early_endpoint',False),'end_silence_s':config['end_silence_s'],'input_device':config['device'],'channel':config['channel'],'ready':(root/'.venv-voice/bin/python').exists() and (root/config['model_dir']/'model.int8.onnx').exists() and (not config.get('early_endpoint',False) or (root/config['vad_model']).exists()),'continuous_listening':False,'automatic_motion':False}
 def listen(self):
  if not self.lock.acquire(blocking=False):raise VoiceBusy('已有录音或识别正在进行')
  try:
   script=Path(__file__).resolve().parents[1]/'voice.sh'
   result=self.run(['bash',str(script),'listen'],capture_output=True,text=True,timeout=25)
   if result.returncode:raise RuntimeError((result.stderr or '语音处理失败')[-1000:])
   payload=json.loads(result.stdout)
   if payload.get('motion_submitted') is not False:raise RuntimeError('语音结果格式错误')
   return payload
  finally:self.lock.release()
