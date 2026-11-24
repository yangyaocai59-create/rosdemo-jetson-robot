import ast,sys,threading,unittest
from pathlib import Path
from types import SimpleNamespace as S
class PreviewDemand(unittest.TestCase):
 def test_actual_subscription_lifecycle(self):
  tree=ast.parse((Path(__file__).resolve().parents[1]/'preview.py').read_text())
  fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='update_subscriptions')
  made=[];destroyed=[]
  def create(*args):made.append((args[0],args[1]));return len(made)
  ns={'lock':threading.Lock(),'clients':0,'subs':[],'frames':{},'n':S(create_subscription=create,destroy_subscription=destroyed.append),'os':S(environ={'PREVIEW_COLOR_TOPIC':'/perception/annotated/compressed'}), 'Image':object,'CompressedImage':bytes,'qos_profile_sensor_data':None,'receive':lambda *a:None}
  exec(compile(ast.Module(body=[fn],type_ignores=[]),'preview.py','exec'),ns)
  ns['update_subscriptions']();self.assertFalse(made)
  ns['clients']=1;ns['update_subscriptions']();self.assertEqual(len(made),2)
  self.assertEqual(made[0],(bytes,'/perception/annotated/compressed'))
  ns['clients']=2;ns['update_subscriptions']();self.assertEqual(len(made),2)
  ns['clients']=0;ns['update_subscriptions']();self.assertEqual(len(destroyed),2);self.assertFalse(ns['subs'])
