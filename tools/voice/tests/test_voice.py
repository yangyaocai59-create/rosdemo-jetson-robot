import json,sys,unittest
from pathlib import Path
from types import SimpleNamespace as S
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'voice'));sys.path.insert(0,str(root/'tasks'))
from intent import propose
from recognize import mono_samples,load_config
from voice_bridge import VoiceBridge,VoiceBusy
class Intent(unittest.TestCase):
 def test_natural_phrases(self):
  for text,action in [('帮我找一下瓶子','find_bottle'),('请帮我找那个瓶子然后拍张照片','find_bottle'),('去找一个瓶子拍照后回来','find_bottle'),('给这个房间建个地图','map_room'),('请开始建图吧','map_room'),('停下来','cancel')]:
   r=propose(text);self.assertEqual(r['action'],action,text);self.assertTrue(r['requires_confirmation'])
 def test_generic_targets(self):
  for text,target in [('去找苹果','apple'),('帮我找一下杯子','cup'),('找书并拍照','book')]:
   r=propose(text);self.assertEqual(r['action'],'find_object');self.assertEqual(r['target'],target);self.assertTrue(r['requires_confirmation'])
 def test_no_more_garbled_aliases(self):
  for text in ['开始见图','早瓶子并拍照','小平子品牌讲','照子并拍照','找瓶子并拍张','找瓶子取消任务查询状态','不要帮我找一下瓶子','他说给这个房间建个地图','帮我找瓶子然后别回来']:
   self.assertEqual(propose(text)['action'],'unknown',text)
 def test_supported(self):
  for text,action in [('找瓶子并拍照','find_bottle'),('帮我找瓶子并拍照。','find_bottle'),('取消任务','cancel'),('现在进行到哪了？','status')]:
   r=propose(text);self.assertEqual(r['action'],action);self.assertTrue(r['requires_confirmation'])
 def test_negative_and_compound_not_commands(self):
  for text in ['不要找瓶子','别停车','找瓶子然后取消任务','他刚才说找瓶子','瓶子','确认','去找汽车','sudo reboot','']:
   self.assertEqual(propose(text)['action'],'unknown')
 def test_bad_input(self):
  for text in (None,{},'找瓶子'*100):self.assertEqual(propose(text)['action'],'unknown')
class PCM(unittest.TestCase):
 def test_select_not_mix(self):
  import numpy as np
  pcm=np.array([[32767,-32768],[0,16384]],dtype='<i2').tobytes()
  self.assertAlmostEqual(mono_samples(pcm,2,1)[0],-1);self.assertAlmostEqual(mono_samples(pcm,2,1)[1],.5)
 def test_invalid_shape(self):
  for raw,channels,channel in [(b'\x00',2,0),(b'\0'*4,2,2),(b'\0'*4,6,0)]:
   with self.assertRaises(ValueError):mono_samples(raw,channels,channel)
 def test_config_matches_observed_usb_profile(self):
  c=load_config();self.assertEqual(c['sample_rate'],16000);self.assertEqual(c['channels'],2);self.assertLessEqual(c['duration_s'],12)
class Bridge(unittest.TestCase):
 def test_proposal_only(self):
  calls=[]
  def run(args,**kwargs):
   calls.append(args);return S(returncode=0,stdout=json.dumps({'text':'找瓶子','intent':propose('找瓶子'),'motion_submitted':False}),stderr='')
  b=VoiceBridge(run);self.assertFalse(b.listen()['motion_submitted']);self.assertEqual(calls[0][-1],'listen');self.assertEqual(len(calls),1)
 def test_failure_releases_lock(self):
  b=VoiceBridge(lambda *a,**k:S(returncode=1,stderr='not present'))
  with self.assertRaises(RuntimeError):b.listen()
  self.assertFalse(b.lock.locked())
 def test_busy(self):
  b=VoiceBridge(lambda *a,**k:self.fail('must not record'));b.lock.acquire()
  with self.assertRaises(VoiceBusy):b.listen()
  b.lock.release()
 def test_invalid_output_not_motion(self):
  b=VoiceBridge(lambda *a,**k:S(returncode=0,stdout='{"motion_submitted":true}',stderr=''))
  with self.assertRaises(RuntimeError):b.listen()
if __name__=='__main__':unittest.main()
