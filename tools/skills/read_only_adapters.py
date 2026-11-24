"""Candidate non-motion adapters around existing readiness/vision logic."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'camera'))
from observation_decision import decide
from capture_validation import require_photo

def _result(request,outcome,code,evidence=None,reason=None):
 return {'schema_version':1,'task_id':request['task_id'],'skill_id':request['skill_id'],
         'invocation_id':request['invocation_id'],'outcome':outcome,'code':code,'reason':reason,
         'evidence':evidence or {},'artifacts':[],'returned':None,'stopped_verified':None}

def readiness_adapter(probe):
 def run(request,cancel):
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  report=probe(request['typed_parameters']['task_type'])
  if not isinstance(report,dict) or type(report.get('ready')) is not bool:raise ValueError('就绪结果格式无效')
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  return _result(request,'succeeded' if report['ready'] else 'failed','READY' if report['ready'] else 'NOT_READY',{'ready':report['ready']})
 return run

def observation_adapter(provider):
 def run(request,cancel):
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  data=provider(request['typed_parameters'],cancel)
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  # Provider must supply a fresh stationary window, not a historic hint.
  candidate=data.get('candidate');now=data['now_ns']
  if candidate is not None and not 0<=now-candidate['stamp_ns']<=1_000_000_000:candidate=None
  decision=decide(candidate,data.get('camera'),data.get('confirmed') is True,data['attempt'],data['elapsed_s'],data['max_seconds'])
  return _result(request,'succeeded','OBSERVATION_DECIDED',{'decision':decision})
 return run

def photo_validation_adapter(provider):
 def run(request,cancel):
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  data=provider(request['typed_parameters']['observation_id'])
  validated=require_photo(data['metadata'],data['target'],data['now_ns'])
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  return _result(request,'succeeded','PHOTO_VALIDATED',{'photo_validation':validated})
 return run
