import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.result_contract import normalize
from framework.errors import TYPED_FAILURES
class TypedFailures(unittest.TestCase):
 def test_all_known_types_independent_of_error_language(self):
  for code,(module,_,_) in TYPED_FAILURES.items():
   r={'error':'失败详情','error_detail':{'code':code,'module':module},'stopped_verified':True}
   self.assertEqual(normalize(r,'find_object')['failure']['code'],code)
   r['stopped_verified']=False
   self.assertEqual(normalize(r,'find_object')['failure']['code'],'STOP_UNVERIFIED')
 def test_unknown_or_mismatched_type_does_not_override(self):
  for detail in ({'code':'INVENTED','module':'capture'},{'code':'CAPTURE_FAILED','module':'base'},{'code':[]},{'code':{}}):
   r=normalize({'error':'unknown failure','error_detail':detail,'stopped_verified':True},'find_object')
   self.assertEqual(r['failure']['source'],'legacy_error_adapter')
if __name__=='__main__':unittest.main()
