"""Check actual pose gate records both old and future TF without relaxing it."""
import ast
import math
from pathlib import Path
from types import SimpleNamespace as S
import pytest


def load_pose(age_ns):
 source=Path(__file__).resolve().parents[1]/'run_object_search.py'
 tree=ast.parse(source.read_text())
 fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='pose')
 recorded=[]; now=10_000_000_000
 transform=S(header=S(stamp=now-age_ns),transform=S(translation=S(x=1.,y=2.),rotation=S(w=1.,x=0.,y=0.,z=0.)))
 class TfTime:
  @staticmethod
  def from_msg(value): return S(nanoseconds=value)
  def __init__(self): pass
 class TaskError(RuntimeError): pass
 ns={'buf':S(lookup_transform=lambda *a:transform),'Time':TfTime,'n':S(get_clock=lambda:S(now=lambda:S(nanoseconds=now)),state={},record=lambda *args:recorded.append(args)),
     'max_tf_age':lambda _:1.,'TaskError':TaskError,'math':math,'phase':'setup'}
 exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),str(source),'exec'),ns)
 return ns['pose'],recorded,TaskError

@pytest.mark.parametrize('age',[1_000_000_001,-100_000_001])
def test_outside_original_limits_is_rejected_and_recorded(age):
 pose,records,error=load_pose(age)
 with pytest.raises(error):pose()
 name,detail=records[0]
 assert name=='pose_time_rejected' and detail['age_ms']==age/1e6 and detail['phase']=='setup'

@pytest.mark.parametrize('age',[1_000_000_000,-100_000_000,20_000_000])
def test_original_limits_still_accepted(age):
 pose,records,_=load_pose(age)
 assert pose()==[1.,2.,0.]
 assert not records
