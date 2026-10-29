#!/usr/bin/env python3
"""Explicit short capture or WAV transcription. Never submits a robot task."""
import argparse,fcntl,json,os,signal,subprocess,sys,time,wave,resource
from pathlib import Path
from intent import propose
BASE=Path(__file__).resolve().parents[2]

def load_config():
 c=json.loads(Path(__file__).with_name('config.json').read_text())
 if c['sample_rate']!=16000 or c['channels']!=2 or c['channel'] not in (0,1):raise ValueError('Expected XVF3800 16kHz stereo; channel must be 0 or 1')
 if not isinstance(c['duration_s'],int) or not 1<=c['duration_s']<=12:raise ValueError('Invalid duration')
 if not .5<=c['end_silence_s']<=1.5:raise ValueError('Invalid speech endpoint silence')
 if c['num_threads'] not in (1,2):raise ValueError('CPU thread limit is 1 or 2')
 return c

def mono_samples(raw,channels,channel):
 import numpy as np
 if channels not in (1,2) or not 0<=channel<channels or len(raw)%(channels*2):raise ValueError('Invalid PCM shape')
 return np.frombuffer(raw,dtype='<i2').reshape(-1,channels)[:,channel].astype('float32')/32768.0

def decode(samples,rate,config):
 import sherpa_onnx
 directory=BASE/config['model_dir']
 recognizer=sherpa_onnx.OfflineRecognizer.from_sense_voice(
  tokens=str(directory/'tokens.txt'),model=str(directory/'model.int8.onnx'),
  num_threads=config['num_threads'],sample_rate=16000,provider='cpu',language='zh',use_itn=True)
 stream=recognizer.create_stream();start=time.monotonic()
 stream.accept_waveform(rate,samples);recognizer.decode_stream(stream)
 text=stream.result.text.strip()
 return {'text':text,'intent':propose(text),'decode_s':time.monotonic()-start,'audio_s':len(samples)/rate,'model':config['model_name'],'provider':'cpu','motion_submitted':False,'channel':config['channel']}

def main():
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['listen','file']);p.add_argument('wav',nargs='?',type=Path);a=p.parse_args()
 c=load_config();started=time.monotonic();endpoint_info=None
 def terminate(*_):raise KeyboardInterrupt
 signal.signal(signal.SIGTERM,terminate)
 lock=open(f'/tmp/rosdemo-voice-{os.getuid()}.lock','a')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('另一条语音正在处理，请稍后再试')
 if a.mode=='listen':
  if c.get('early_endpoint',False):
   from endpoint import SpeechEndpoint,capture
   endpoint=SpeechEndpoint(c,BASE)
   print(f"请说话，说完停顿约{c['end_silence_s']}秒自动结束；最长录音{c['duration_s']}秒，本命令不会控制车辆。",file=sys.stderr,flush=True)
   raw,endpoint_info=capture(c,endpoint,mono_samples)
  else:
   print(f"开始录音{c['duration_s']}秒，请说话；本命令不会控制车辆。",file=sys.stderr,flush=True)
   with subprocess.Popen(['arecord','-q','-D',c['device'],'-t','raw','-f','S16_LE','-r',str(c['sample_rate']),'-c',str(c['channels']),'-d',str(c['duration_s'])],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as recorder:
    try:raw,err=recorder.communicate(timeout=c['duration_s']+4)
    finally:
     if recorder.poll() is None:recorder.kill();recorder.communicate()
    if recorder.returncode:raise RuntimeError('录音失败：'+err.decode(errors='replace')[-800:])
   if len(raw)<c['sample_rate']*c['channels']*2*(c['duration_s']-.2):raise RuntimeError('录音提前结束')
   endpoint_info={'reason':'fixed_duration','speech_detected':None,'recorded_s':len(raw)/(c['sample_rate']*c['channels']*2)}
  samples=mono_samples(raw,c['channels'],c['channel']);rate=c['sample_rate']

 else:
  if a.wav is None:p.error('file模式需要WAV路径')
  with wave.open(str(a.wav),'rb') as w:
   if w.getsampwidth()!=2 or w.getcomptype()!='NONE':raise ValueError('Use PCM signed-16 WAV')
   rate=w.getframerate();channels=w.getnchannels()
   if not 8000<=rate<=48000 or w.getnframes()>rate*30:raise ValueError('WAV限制为8–48kHz、最长30秒')
   samples=mono_samples(w.readframes(w.getnframes()),channels,0 if channels==1 else c['channel'])
 import numpy as np
 rms=float(np.sqrt(np.mean(samples*samples))) if len(samples) else 0.
 signal_info={'rms_dbfs':round(20*float(np.log10(max(rms,1e-10))),1),'peak':round(float(np.max(np.abs(samples))),4) if len(samples) else 0.,'clipped_fraction':round(float(np.mean(np.abs(samples)>=.999)),5) if len(samples) else 0.}
 if endpoint_info and endpoint_info['reason']=='no_speech':
  report={'text':'','intent':{'action':'unknown','message':'未检测到说话，请靠近麦克风再试','requires_confirmation':True},'decode_s':0.,'audio_s':len(samples)/rate,'model':c['model_name'],'provider':'cpu','motion_submitted':False,'channel':c['channel']}
 else:
  report=decode(samples,rate,c)
  if endpoint_info and endpoint_info['reason']=='max_duration':
   report['intent']={'action':'unknown','message':'已达到录音上限，可能未说完；请缩短为一个任务后重试','requires_confirmation':True}
 report['endpoint']=endpoint_info;report['input_signal']=signal_info;report.update(total_s=time.monotonic()-started,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
 print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'error':str(e),'motion_submitted':False},ensure_ascii=False),file=sys.stderr);sys.exit(1)
