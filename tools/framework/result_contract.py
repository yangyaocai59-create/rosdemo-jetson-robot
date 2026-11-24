"""Versioned outcome adapter for existing executors; no control decisions."""
import copy,json
from framework.contracts import classify
from framework.errors import TYPED_FAILURES,TYPED_REASON_MESSAGES
from framework.policy import POLICY

def photo_saved_fact(result):
 """Project the reported path's shape, not file existence or image integrity."""
 if 'photo' not in result:return None
 photo=result.get('photo')
 if photo is None:return False
 if not isinstance(photo,dict):return None
 if 'saved' not in photo:return None
 path=photo['saved']
 if path is None or path=='':return False
 if not isinstance(path,str) or not path.strip() or len(path)>4096:return None
 return True

def capture_confirmation(result):
 """True only with explicit capture evidence; missing legacy facts stay unknown."""
 photo=result.get('photo') if isinstance(result.get('photo'),dict) else {}
 saved=photo_saved_fact(result)
 if saved is not True:return saved
 perception=result.get('perception_result') if isinstance(result.get('perception_result'),dict) else {}
 if photo.get('capture_mode')=='visual_evidence':
  if result.get('capture_warning') or perception.get('target_confirmed') is False:return False
  if perception.get('target_confirmed') is True and photo.get('confirmation_rule')=='two_distinct_frames':return True
  return None
 if result.get('capture_warning') or perception.get('target_confirmed') is False or perception.get('map_position_confirmed') is False:return False
 if perception.get('target_confirmed') is True and perception.get('map_position_confirmed') is True:return True
 return None

def validate_mapping_process_cleanup(value):
 """Optional v1 evidence; never reinterpret process exit as physical stop."""
 required={'schema_version','scope','created','leader_exited','process_group_gone',
           'cleanup_verified','signals_sent','reason_code','stopped_verified'}
 if not isinstance(value,dict) or set(value)!=required:raise ValueError('建图进程清理记录字段不完整')
 if type(value['schema_version']) is not int or value['schema_version']!=1 or value['scope']!='registered_mapping_launch_group_only':raise ValueError('不支持的建图进程清理版本或范围')
 if any(type(value[key]) is not bool for key in ('created','cleanup_verified')):raise ValueError('建图进程清理标志须为布尔值')
 if any(value[key] is not None and type(value[key]) is not bool for key in ('leader_exited','process_group_gone')):raise ValueError('建图进程退出证据须为布尔值或null')
 signals=value['signals_sent']
 if not isinstance(signals,list) or any(type(sig) is not int for sig in signals) or tuple(signals) not in ((),(2,),(2,15)):raise ValueError('建图进程清理信号顺序无效')
 if value['stopped_verified'] is not None:raise ValueError('进程清理不能声明实际车轮停车')
 reason=value['reason_code']
 if reason is not None and (not isinstance(reason,str) or not reason or len(reason)>128 or not reason.isprintable()):raise ValueError('建图进程清理原因无效')
 if value['created'] is False:
  if any(value[key] is not None for key in ('leader_exited','process_group_gone','reason_code')) or signals or value['cleanup_verified'] is not True:raise ValueError('未创建的进程不能伪造退出记录')
 elif value['cleanup_verified'] is True:
  if value['leader_exited'] is not True or value['process_group_gone'] is not True or reason is not None:raise ValueError('清理完成须有独立进程组消失证据')
 elif reason is None:raise ValueError('未确认的进程清理须保留原因')
 return value

def cleanup_incomplete(result):
 errors=result.get('cleanup_errors',[])
 if not isinstance(errors,list) or bool(errors):return True
 if result.get('process_cleanup') is not None:
  try:return validate_mapping_process_cleanup(result['process_cleanup'])['cleanup_verified'] is not True
  except ValueError:return True
 return False

def validate_terminal(result,expected_task_id=None):
 """Reject malformed executor receipts before trusting stop/return facts."""
 if not isinstance(result,dict):raise ValueError('最终结果须为JSON对象')
 try:json.dumps(result,allow_nan=False)
 except (TypeError,ValueError,OverflowError,RecursionError) as exc:raise ValueError('最终结果包含非有限值或无法序列化的内容') from exc
 if 'result_schema_version' in result and (type(result['result_schema_version']) is not int or result['result_schema_version']!=1):raise ValueError('不支持的最终结果版本')
 owner=result.get('task_id')
 if owner is not None and (not isinstance(owner,str) or not owner.strip() or len(owner)>128 or not owner.isprintable()):raise ValueError('结果任务ID无效')
 if expected_task_id is not None and owner is not None and owner!=expected_task_id:raise ValueError('结果任务ID不匹配')
 for key in ('stopped_verified','returned','saved','mapping_complete','cancelled'):
  if key in result and not isinstance(result[key],bool):raise ValueError('最终结果字段须为布尔值：'+key)
 for key in ('photo','mapping_result','failure','error_detail','perception_result'):
  if result.get(key) is not None and not isinstance(result[key],dict):raise ValueError('最终结果字段须为对象：'+key)
 if result.get('process_cleanup') is not None:
  cleanup=validate_mapping_process_cleanup(result['process_cleanup'])
  if cleanup['cleanup_verified'] is not True and not cleanup_incomplete({'cleanup_errors':result.get('cleanup_errors',[])}):raise ValueError('进程清理未确认却缺少交接错误；保留占用')
 if result.get('error') is not None and not isinstance(result['error'],str):raise ValueError('最终错误须为文字或null')
 photo=result.get('photo')
 if photo is not None and 'saved' in photo and photo['saved'] is not None and (not isinstance(photo['saved'],str) or not photo['saved'].strip() or len(photo['saved'])>4096):raise ValueError('照片路径无效')
 perception=result.get('perception_result') or {}
 for key in ('target_confirmed','map_position_confirmed','recognized_and_photographed','depth_available'):
  if key in perception and perception[key] is not None and type(perception[key]) is not bool:raise ValueError('感知结果字段须为布尔值或null：'+key)
 return result

def bind_task_id(result,task_id):
 """Attach the producer's task ID; null retains standalone/legacy semantics."""
 validate_terminal({'task_id':task_id})
 row=copy.deepcopy(result);row['task_id']=task_id
 return row

def normalize(result,task):
 r=copy.deepcopy(result);raw=r.get('mapping_result') if isinstance(r.get('mapping_result'),dict) else {};error=r.get('error')
 perception=r.get('perception_result') if isinstance(r.get('perception_result'),dict) else {}
 saved=photo_saved_fact(r);photo_exists=saved is True
 confirmation=capture_confirmation(r)
 if not error and raw.get('state')=='FAULT':error=raw.get('reason') or 'Mapping fault without reason'
 if not error and raw.get('return_state')=='FAILED':error=raw.get('return_reason') or 'Return failed without reason'
 if error:r['error']=error
 failure=classify(error,r.get('phase'),r.get('stopped_verified',False));source='legacy_error_adapter' if error else 'result_fields'
 detail=r.get('error_detail') if isinstance(r.get('error_detail'),dict) else {}
 code=detail.get('code')
 definition=TYPED_FAILURES.get(code) if isinstance(code,str) else None
 if r.get('stopped_verified') is True and error and definition and detail.get('module')==definition[0]:
  failure=dict(code=detail['code'],retry=definition[1],return_allowed=False,message=definition[2]);source='typed_executor_error'
  reason=detail.get('reason')
  if isinstance(reason,str) and (detail['code'],reason) in TYPED_REASON_MESSAGES:
   failure.update(reason=reason,message=TYPED_REASON_MESSAGES[(detail['code'],reason)])
 if r.get('stopped_verified') is True and cleanup_incomplete(r):
  failure=dict(code='HANDOFF_UNCONFIRMED',retry='manual',return_allowed=False,message='控制权交接未确认，请核对任务及停车证据');source='result_fields'
 elif r.get('stopped_verified') is True and not error:
  if r.get('cancelled') is True:
   failure=dict(code='CANCELLED',retry='explicit_new_request',return_allowed=False,message='用户已取消，保持停车')
  elif task=='map_room' and r.get('saved') is not True:
   failure=dict(code='MAP_SAVE_FAILED',retry='manual',return_allowed=False,message='地图未确认保存，请检查文件和磁盘')
  elif r.get('returned') is not True:
   failure=dict(code='RETURN_INCOMPLETE',retry='explicit_recovery',return_allowed=False,message='返航未完成，需先核对现场、定位和任务记录')
  elif task=='map_room' and r.get('mapping_complete') is not True:
   failure=dict(code='MAP_PARTIAL',retry='explicit_new_request',return_allowed=False,message='已保存部分地图并返航，不代表全覆盖')
  elif task in ('find_object','find_bottle','resume_search') and perception.get('target_confirmed') is True and not photo_exists:
   failure=dict(code='CAPTURE_FAILED',retry='explicit_new_request',return_allowed=False,message='已识别目标，但照片未保存；已返航停车')
  elif r.get('capture_warning') or (photo_exists and confirmation is not True):
   failure=dict(code='CAPTURE_UNCONFIRMED',retry='explicit_new_request',return_allowed=False,message='照片未通过确认，已返航停车')
  elif task in ('find_object','find_bottle','resume_search') and not photo_exists:
   failure=dict(code='TARGET_NOT_CONFIRMED',retry='explicit_new_request',return_allowed=False,message='本轮未确认目标，已返航；不代表场地没有目标')
 owner={'BASE_FAULT':'base','VISION_UNAVAILABLE':'perception','LOCALIZATION_OR_MAP':'localization','SAFETY_GATE':'safety','HANDOFF_UNCONFIRMED':'safety','MAP_SAVE_FAILED':'mapping','MAP_PARTIAL':'mapping','CAPTURE_FAILED':'capture','CAPTURE_UNCONFIRMED':'capture','RETURN_FAILED':'navigation','RETURN_INCOMPLETE':'navigation','STOP_UNVERIFIED':'safety','TARGET_NOT_CONFIRMED':'search'}
 severity='none' if failure['code']=='NONE' else 'warning' if failure['code'] in ('MAP_PARTIAL','TARGET_NOT_CONFIRMED','CAPTURE_UNCONFIRMED','CANCELLED') else 'error'
 failure.update(schema_version=1,module=definition[0] if source=='typed_executor_error' else 'navigation' if failure['code']=='NAVIGATION_FAILED' else owner.get(failure['code'],'task'),severity=severity,source=source,automatic_retry=False,raw_error=error)
 r['failure']=failure;r['result_schema_version']=1
 recognized=perception.get('target_confirmed')
 position=perception.get('map_position_confirmed')
 confirmed=confirmation
 depth=perception.get('depth_available')
 def bool_or_unknown(value):return value if type(value) is bool else None
 r['capabilities_result']={'map_saved':bool_or_unknown(r.get('saved')) if task=='map_room' else None,'mapping_complete':bool_or_unknown(r.get('mapping_complete')) if task=='map_room' else None,'target_confirmed':bool_or_unknown(recognized),'depth_available':bool_or_unknown(depth),'map_position_confirmed':bool_or_unknown(position),'photo_saved':saved,'photo_confirmed':confirmed,'returned':bool_or_unknown(r.get('returned')),'stopped_verified':bool_or_unknown(r.get('stopped_verified'))}
 return r

CONTRACT={'schema_version':1,'transport':'authenticated_http_and_existing_process_adapters','ros_action_servers_implemented':False,'request_fields':['task','request_id','allow_motion'],'progress_fields':['id','state','message','started_unix_s','cancel_requested'],'result_fields':['result_schema_version','capabilities_result','failure'],'shared_status_endpoint':'/api/v1/status','status_consumers':['web','voice_confirmation'],'task_outcome_facts':['target_confirmed','map_position_confirmed','photo_saved','returned','stopped_verified'],'unknown_fact_is_not_success':True,'cancel_semantics':'request_cancel_then_verify_stop','automatic_retry':False,'failed_stop_requires_operator':True,'proposals_execute_motion':False,'speech_synthesis_implemented':True,'speech_synthesis_enabled':POLICY['feedback']['speech_output_enabled'],'model_planner_enabled':False}
