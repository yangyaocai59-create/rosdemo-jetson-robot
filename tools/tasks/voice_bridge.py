"""Explicit recording request -> transcript proposal. No Manager/start dependency."""
import json,subprocess,threading,time
from pathlib import Path
from owned_audio_process import terminate_and_reap,group_gone
from voice.interaction import AudioInterlock
from framework.authority_protocol import AuthorityError
class VoiceBusy(Exception):pass
class VoiceBridge:
 def __init__(self,run=None,*,audio=None):
  self.lock=threading.Lock();self.run=run or self._run_owned;self.listening=False
  self.audio=audio or AudioInterlock();self._audio_cleanup_verified=False
  self._audio_lifecycle_observed=False
  self._lifecycle=threading.Lock();self._closing=threading.Event();self._idle=threading.Event();self._idle.set()
 def _run_owned(self,args,*,capture_output,text,timeout):
  """Reap only this invocation's new process group, including its recorder."""
  self._audio_cleanup_verified=True  # no child exists before Popen succeeds
  self._audio_lifecycle_observed=True
  if self._closing.is_set():raise RuntimeError('语音服务正在关闭')
  with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL,
                        text=text,start_new_session=True) as child:
   self._audio_cleanup_verified=False
   deadline=time.monotonic()+timeout
   try:
    while True:
     if self._closing.is_set():raise RuntimeError('语音服务已关闭，录音已取消')
     remaining=deadline-time.monotonic()
     if remaining<=0:raise subprocess.TimeoutExpired(args,timeout)
     try:
      out,err=child.communicate(timeout=min(.2,remaining))
      self._audio_cleanup_verified=group_gone(child.pid)
      return subprocess.CompletedProcess(args,child.returncode,out,err)
     except subprocess.TimeoutExpired:pass
   except BaseException:
    # The group was created solely for this invocation; never kill by name.
    terminate_and_reap(child)
    self._audio_cleanup_verified=True
    raise
 def info(self):
  root=Path(__file__).resolve().parents[2]
  config=json.loads((root/'tools/voice/config.json').read_text())
  return {'language':'zh','model':config['model_name'],'record_seconds':config['duration_s'],'early_endpoint':config.get('early_endpoint',False),'end_silence_s':config['end_silence_s'],'input_device':config['device'],'channel':config['channel'],'ready':(root/'.venv-voice/bin/python').exists() and (root/config['model_dir']/'model.int8.onnx').exists() and (not config.get('early_endpoint',False) or (root/config['vad_model']).exists()),'continuous_listening':False,'automatic_motion':False}
 def listen(self):
  owner='recording';generation=None
  with self._lifecycle:
   if self._closing.is_set():raise RuntimeError('语音服务正在关闭')
   if not self.lock.acquire(blocking=False):raise VoiceBusy('录音或播报正在进行，请稍后再试')
   self._idle.clear()
  try:
   try:generation=self.audio.acquire('RECORDING',owner,timeout_s=25)
   except AuthorityError as exc:raise VoiceBusy('录音、播报或音频清理正在进行，请稍后再试') from exc
   self.listening=True
   self._audio_cleanup_verified=False
   self._audio_lifecycle_observed=False
   script=Path(__file__).resolve().parents[1]/'voice.sh'
   result=self.run(['bash',str(script),'listen'],capture_output=True,text=True,timeout=25)
   # An injected runner has the same owned-and-reaped return contract.
   if not self._audio_lifecycle_observed:self._audio_cleanup_verified=True
   if not self._audio_cleanup_verified:raise RuntimeError('录音进程已退出，但音频进程组清理未确认')
   if result.returncode:raise RuntimeError((result.stderr or '语音处理失败')[-1000:])
   payload=json.loads(result.stdout)
   if payload.get('motion_submitted') is not False:raise RuntimeError('语音结果格式错误')
   return payload
  finally:
   try:
    if generation is not None:
     self.audio.complete(owner,generation,child_cleanup_verified=self._audio_cleanup_verified)
   finally:
    with self._lifecycle:
     self.listening=False;self.lock.release();self._idle.set()
 def request_stop(self):
  """Prevent new recordings and signal an owned invocation to stop."""
  with self._lifecycle:self._closing.set()
 def close(self,timeout=2):
  """Cancel this bridge's in-flight recording; does not affect other processes."""
  self.request_stop()
  return self._idle.wait(timeout)
