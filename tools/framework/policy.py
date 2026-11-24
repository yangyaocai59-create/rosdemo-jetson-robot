"""Validated policy shared by task, speech and perception; no hardware access."""
import copy,hashlib,json,math
from dataclasses import asdict,dataclass
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/'config/robot_policy.json'
def load(path=PATH):
 p=json.loads(Path(path).read_text());s=p['search']
 if p.get('schema_version')!=1:raise ValueError('Unsupported policy schema')
 v=p['localization']['max_tf_age_s']
 if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not .1<=v<=1.0:raise ValueError('Invalid TF age limit')
 if not s['supported_targets'] or set(s['supported_targets'])-{'bottle','apple','cup','book'}:raise ValueError('Unsupported detector target')
 if s['default_target'] not in s['supported_targets']:raise ValueError('Invalid default target')
 limits={'confirmation_confidence':(.35,.95),'depth_min_m':(.4,1),'depth_max_m':(1,2.5),'confirmation_frames':(3,10),'empty_view_min_frames':(15,60),'empty_view_min_span_s':(2.4,3.0),'empty_view_max_gap_s':(.05,.5),'empty_view_max_age_s':(.05,.5),'capture_timeout_s':(3,12),'max_seconds':(150,600),'max_stations':(1,22),'candidate_cooldown_s':(10,60),'return_reserve_s':(120,200)}
 for k,(lo,hi) in limits.items():
  v=s[k]
  if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi:raise ValueError('Invalid policy: '+k)
 for k in ('confirmation_frames','max_stations','empty_view_min_frames'):
  if not isinstance(s[k],int):raise ValueError('Expected integer: '+k)
 if s['depth_min_m']>=s['depth_max_m']:raise ValueError('Invalid depth interval')
 recognition=s.get('recognition');capture=s.get('capture')
 if not isinstance(recognition,dict) or recognition.get('mode') not in ('two_frame_class','strict'):raise ValueError('Invalid recognition mode')
 if not isinstance(capture,dict) or capture.get('mode') not in ('visual_evidence','strict'):raise ValueError('Invalid capture mode')
 if type(recognition.get('required_frames')) is not int or recognition['required_frames']!=2:raise ValueError('Invalid required recognition frames')
 for key in ('confirmation_window_s','max_frame_age_s'):
  v=recognition.get(key)
  if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not .05<=v<=1.0:raise ValueError('Invalid recognition setting: '+key)
 for key in ('require_consecutive','require_single_instance','require_depth','require_centering'):
  if type(recognition.get(key)) is not bool:raise ValueError('Invalid recognition setting: '+key)
 for key in ('require_target_map_position','use_confirmation_frames'):
  if type(capture.get(key)) is not bool:raise ValueError('Invalid capture setting: '+key)
 v=capture.get('station_observe_s')
 if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not .1<=v<=12:raise ValueError('Invalid station observation time')
 if recognition['mode']=='two_frame_class' and (any(recognition[k] for k in ('require_consecutive','require_single_instance','require_depth','require_centering')) or capture['mode']!='visual_evidence' or capture['require_target_map_position'] or not capture['use_confirmation_frames']):raise ValueError('Incompatible two-frame visual policy')
 if recognition['mode']=='strict' and capture['mode']!='strict':raise ValueError('Incompatible strict recognition policy')
 if s['use_historical_targets'] or p['ownership']['automatic_motion_on_boot'] or p['ownership']['automatic_fault_clear']:raise ValueError('Unsupported automatic behavior')
 if not isinstance(p['feedback']['speech_output_enabled'],bool):raise ValueError('Invalid speech output setting')
 if not 30<=p['feedback']['progress_interval_s']<=120:raise ValueError('Invalid progress interval')
 for k in ('min_disk_free_gib','memory_warning_available_mib','temperature_warning_c'):
  v=p['resources'][k]
  if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:raise ValueError('Invalid resource threshold')
 return p
POLICY=load()

@dataclass(frozen=True)
class EffectiveSearchPolicy:
 """Actual executor semantics, including the explicitly selected legacy path."""
 mode:str
 required_frames:int
 confirmation_window_s:float
 max_frame_age_s:float
 require_consecutive:bool
 require_single_instance:bool
 require_depth:bool
 require_centering:bool
 require_target_map_position:bool
 use_confirmation_frames:bool
 confirmation_confidence:float
 capture_mode:str

def effective_search_policy(policy=None):
 """Resolve once; the legacy frame count never controls two-frame mode.

 Strict-mode values describe the existing strict executor, which imposes
 these conditions independently of the two-frame configuration flags.
 """
 search=(POLICY if policy is None else policy)['search']
 recognition=search['recognition'];capture=search['capture'];mode=recognition['mode']
 if mode=='two_frame_class':
  if capture.get('mode')!='visual_evidence' or recognition.get('required_frames')!=2 or any(recognition.get(k) is not False for k in ('require_consecutive','require_single_instance','require_depth','require_centering')) or capture.get('require_target_map_position') is not False or capture.get('use_confirmation_frames') is not True:
   raise ValueError('Incompatible two-frame visual policy')
  return EffectiveSearchPolicy(mode,2,float(recognition['confirmation_window_s']),float(recognition['max_frame_age_s']),False,False,False,False,False,True,float(search['confirmation_confidence']),'visual_evidence')
 if mode=='strict':
  if capture.get('mode')!='strict':raise ValueError('Incompatible strict recognition policy')
  return EffectiveSearchPolicy(mode,search['confirmation_frames'],2.0,1.0,True,True,True,True,True,False,float(search['confirmation_confidence']),'strict')
 raise ValueError('Invalid recognition mode')

def snapshot():
 p=copy.deepcopy(POLICY);blob=json.dumps(p,sort_keys=True,separators=(',',':')).encode()
 return {'policy':p,'sha256':hashlib.sha256(blob).hexdigest(),
         'effective_search':asdict(effective_search_policy())}
def target_name(value):
 if value not in POLICY['search']['supported_targets']:raise ValueError('Unsupported target: '+str(value))
 return POLICY['search']['supported_targets'][value]
