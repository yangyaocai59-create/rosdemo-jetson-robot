import json,subprocess,sys,unittest,wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from endpoint import capture,SpeechEndpoint
from recognize import mono_samples,load_config,BASE

class FakeEndpoint:
 def __init__(self,after=None):self.after=after;self.count=0;self.detected=False
 def accept(self,samples):
  self.count+=1
  self.detected=self.after is not None
  return self.after is not None and self.count>=self.after

class Capture(unittest.TestCase):
 def run_capture(self,raw_bytes,after=None):
  children=[]
  def spawn(args,**kw):
   # Pipe test bytes, never invoke arecord or any robot command.
   p=subprocess.Popen([sys.executable,'-c',f'import sys;sys.stdout.buffer.write(bytes({raw_bytes}));sys.stdout.buffer.flush()'],**kw);children.append(p);return p
  c=load_config();c['duration_s']=1
  try:return capture(c,FakeEndpoint(after),mono_samples,spawn)
  finally:
   for p in children:self.assertIsNotNone(p.poll())
 def test_no_speech_bounded_and_reaped(self):
  raw,r=self.run_capture(64000);self.assertEqual(len(raw),64000);self.assertEqual(r['reason'],'no_speech')
 def test_sentence_ends_early(self):
  raw,r=self.run_capture(64000,3);self.assertEqual(r['reason'],'speech_end');self.assertLess(len(raw),64000)
 def test_disconnect_is_not_sentence_end(self):
  with self.assertRaisesRegex(RuntimeError,'意外结束'):self.run_capture(1000)
 def test_unfinished_speech_hits_limit(self):
  raw,r=self.run_capture(64000,999);self.assertEqual(r['reason'],'max_duration');self.assertTrue(r['speech_detected'])

class RealVad(unittest.TestCase):
 def test_official_file_and_silence_no_recording(self):
  import numpy as np
  c=load_config();detector=SpeechEndpoint(c,BASE)
  with wave.open(str(BASE/c['model_dir']/'test_wavs/zh.wav'),'rb') as w:
   samples=mono_samples(w.readframes(w.getnframes()),w.getnchannels(),0)
  ended=False
  for frame in np.array_split(np.concatenate([samples,np.zeros(16000*2,dtype='float32')]),240):
   if detector.accept(frame):ended=True;break
  self.assertTrue(detector.detected);self.assertTrue(ended)
 def test_silence_no_false_command(self):
  import numpy as np
  c=load_config();detector=SpeechEndpoint(c,BASE)
  for _ in range(190):self.assertFalse(detector.accept(np.zeros(512,dtype='float32')))
  self.assertFalse(detector.detected)
if __name__=='__main__':unittest.main()
