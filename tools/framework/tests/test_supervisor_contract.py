import ast,sys,unittest
from pathlib import Path
from types import SimpleNamespace as S
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.errors import supervisor_error,TaskError
from framework.result_contract import normalize

class SupervisorContract(unittest.TestCase):
 def test_native_codes_and_legacy_fallback(self):
  for code,module in [('BASE_FAULT','base'),('TF_STALE','safety'),('NONE','safety')]:
   exc=supervisor_error({'status_schema_version':2,'ready_error_code':code,'ready_error':'翻译后的文本'})
   self.assertIsInstance(exc,TaskError);self.assertEqual(exc.detail['module'],module)
   r=normalize({'error':str(exc),'error_detail':exc.detail,'stopped_verified':False},'find_object')
   self.assertEqual(r['failure']['code'],'STOP_UNVERIFIED')
  self.assertNotIsInstance(supervisor_error({'ready_error':'Base fault: HEALTH_MANAGER'}),TaskError)
 def test_native_producer_codes_preserve_old_text_and_priority(self):
  path=Path(__file__).resolve().parents[3]/'src/rosdemo_exploration/scripts/exploration_session.py'
  tree=ast.parse(path.read_text());cls=next(x for x in tree.body if isinstance(x,ast.ClassDef))
  methods=[x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name in ('readiness','readiness_detail')]
  module=ast.Module(body=[ast.ClassDef(name='Probe',bases=[],keywords=[],body=methods,decorator_list=[])],type_ignores=[])
  env={'time':S(monotonic=lambda:100),'rclpy':S(time=S(Time=lambda:None)),'TransformException':RuntimeError}
  exec(compile(ast.fix_missing_locations(module),str(path),'exec'),env)
  p=env['Probe']();p.get_parameter=lambda _:S(value=False);p.tf_max_age=1.0
  p.expected_cmd_vel_publisher='scan_cmd_vel_guard'
  p.get_clock=lambda:S(now=lambda:S(nanoseconds=100_000_000_000))
  p.external=False;p.motion=True;p.base_health_receive=100;p.base_fault='Base fault: TEST'
  self.assertEqual(p.readiness_detail(),('BASE_FAULT','Base fault: TEST'))
  self.assertEqual(p.readiness(),'Base fault: TEST')
  p.base_health_receive=0
  self.assertEqual(p.readiness_detail()[0],'BASE_HEALTH_STALE')
  p.base_health_receive=100;p.base_fault='';p.last={};p.headers={}
  self.assertEqual(p.readiness_detail(),('SCAN_STALE','Missing/stale scan'))
  p.last=p.headers={'scan':100,'odom':100,'map':100}
  p.tf=S(lookup_transform=lambda *a:S(header=S(stamp=S(sec=100,nanosec=0))))
  p.get_publishers_info_by_topic=lambda _: [S(node_name='scan_cmd_vel_guard')]
  p.resume=S(get_subscription_count=lambda:1);p.cancel=S(service_is_ready=lambda:True)
  self.assertEqual(p.readiness_detail(),('NONE',''));self.assertEqual(p.readiness(),'')
  p.expected_cmd_vel_publisher='foundation_lease_guard'
  self.assertEqual(p.readiness_detail()[0],'CMD_PUBLISHER_CONFLICT')
  p.get_publishers_info_by_topic=lambda _: [S(node_name='foundation_lease_guard')]
  self.assertEqual(p.readiness_detail(),('NONE',''))
  p.tf=S(lookup_transform=lambda *a:S(header=S(stamp=S(sec=99,nanosec=200000000))))
  self.assertEqual(p.readiness_detail()[0],'NONE')
  p.tf=S(lookup_transform=lambda *a:S(header=S(stamp=S(sec=98,nanosec=900000000))))
  self.assertEqual(p.readiness_detail()[0],'TF_STALE')
  self.assertAlmostEqual(p.tf_observed_age,1.1)
  p.tf=S(lookup_transform=lambda *a:S(header=S(stamp=S(sec=100,nanosec=0))))
  p.cancel=S(service_is_ready=lambda:False)
  self.assertEqual(p.readiness_detail()[0],'CANCEL_SERVICE_UNAVAILABLE')
if __name__=='__main__':unittest.main()
