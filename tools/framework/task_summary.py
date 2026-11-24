"""Presentation-only task receipts. Never authorize recovery or alter evidence."""
from framework.contracts import classify
from framework.result_contract import normalize,photo_saved_fact

FINISH_REASONS={
 'unreachable_or_persistently_blocked':'剩余区域没有安全可达的观察位置，或持续被阻挡',
 'time_limit':'达到本轮时间上限',
 'returned_to_start':'已返回本轮出发点',
}

CAPTURE_REASONS={
 'CAPTURE_PROCESS_FAILED':('拍照程序未成功完成；具体是文件写入、图像或其他错误需查看拍照日志','检查磁盘空间、结果目录权限及拍照日志，确认问题后再安排任务。'),
 'CAPTURE_TIMEOUT':('拍照等待超时','查看相机、识别与定位TF是否持续更新，再检查拍照日志。'),
 'CAPTURE_UNEXPECTED_RESULT':('拍照程序返回了无法识别的结果','保留任务目录和拍照日志，检查程序输出。'),
 'PHOTO_POLICY_REJECTED':('照片未通过目标、深度或坐标的验收条件','查看原始错误和拍照元数据，检查目标、深度与定位TF。'),
 'PHOTO_STALE':('照片时间戳已过期','检查相机和识别时间戳以及系统时间同步。'),
}

def observation_reason(r):
 """Summarize evidence, not a definitive cause or permission to move."""
 windows=r.get('observation_diagnostics')
 if not isinstance(windows,list):return None
 windows=[w for w in windows if isinstance(w,dict)]
 if not windows:return None
 candidates=sum(w.get('candidate_frames',0) for w in windows if isinstance(w.get('candidate_frames'),int))
 no_depth=sum(w.get('candidate_no_usable_depth_frames',0) for w in windows if isinstance(w.get('candidate_no_usable_depth_frames'),int))
 eligible=sum(w.get('confirmation_eligible_frames',0) for w in windows if isinstance(w.get('confirmation_eligible_frames'),int))
 if not candidates:return '本轮静止观察窗口未记录到目标候选；可能被遮挡或未进入视野。'
 if r.get('search_recognition_mode')=='two_frame_class' and not any(w.get('confirmed') is True for w in windows):return '本轮记录到目标候选，但没有确认两张不同的新鲜图像；请查看识别和图像证据。'
 if not eligible and no_depth==candidates:return '本轮记录到目标候选，但这些候选均无符合范围的深度；还需结合识别分数和图像检查。'
 if not any(w.get('confirmed') is True for w in windows):return '本轮有目标候选，但没有观察窗口通过连续确认；可能涉及帧数、深度或目标一致性。'
 return None

def summary(task):
 if not task:return None
 r=task.get('result') if isinstance(task.get('result'),dict) else {};raw=r.get('mapping_result') if isinstance(r.get('mapping_result'),dict) else {}
 final=task.get('state') in ('finished','interrupted')
 def flag(key):
  if not final or key not in r:return '尚未确认'
  return '已确认' if r[key] is True else '未确认' if key=='stopped_verified' else '未完成'
 is_map=task.get('task')=='map_room'
 error=r.get('error')
 if not error and raw.get('state')=='FAULT':error=raw.get('reason')
 if not error and raw.get('return_state')=='FAILED':error=raw.get('return_reason')
 failure=normalize(r,task.get('task'))['failure'] if final else None
 checks=[{'name':'停车','status':flag('stopped_verified')},{'name':'返航','status':flag('returned')}]
 if is_map:
  checks=[{'name':'地图保存','status':flag('saved')},{'name':'探索完整','status':flag('mapping_complete')}]+checks
 else:
  capabilities=normalize(r,task.get('task'))['capabilities_result'] if final else {}
  def evidence_status(value):return '已确认' if value is True else '未确认' if value is False else '无证据'
  checks=[{'name':'确认照片','status':'已保存' if capabilities.get('photo_confirmed') is True else '未确认' if final else '尚未确认'}]+checks+[
          {'name':'目标识别','status':evidence_status(capabilities.get('target_confirmed')) if final else '尚未确认'},
          {'name':'地图坐标','status':evidence_status(capabilities.get('map_position_confirmed')) if final else '尚未确认'}]
 detail=r.get('error_detail') or {}
 reason=None;recommendation=None
 if isinstance(detail,dict) and detail.get('code')=='CAPTURE_FAILED' and detail.get('module')=='capture':
  reason,recommendation=CAPTURE_REASONS.get(detail.get('reason'),('照片采集或校验失败，具体原因见任务日志','检查拍照日志和设备状态。'))
 elif failure and failure['code']=='BASE_FAULT':
  evidence=r.get('base_fault_evidence') or {}
  if not isinstance(evidence,dict):evidence={}
  reason='底盘报告故障'+('：'+str(evidence['name']) if evidence.get('name') else '')+'。故障与导航终止时间接近，具体触发原因仍需核查。'
 elif failure and failure['code'] in ('RETURN_FAILED','RETURN_INCOMPLETE'):
  reason='返航未确认完成；实际原因需核对现场、定位和导航日志。'
  recommendation='先核对当前位姿、通道和本轮出发点，再决定是否手动恢复。'
 elif failure and failure['code']=='CAPTURE_FAILED':
  reason='已识别目标，但没有确认保存照片；具体原因见任务日志。'
  recommendation='检查照片证据、磁盘空间与写入日志。'
 elif r.get('capture_warning'):
  reason='拍照窗口没有获得同时满足目标、深度和图像时刻TF条件的照片；现有证据不能确定唯一原因。'
  recommendation='检查识别画面、深度数据、TF与拍照日志。'
 elif final and failure and failure['code']=='CAPTURE_UNCONFIRMED':
  reason='照片记录的目标或地图坐标证据缺失或不一致，不能判定照片已确认。'
  recommendation='保留照片及元数据，核对目标、深度和图像时刻TF。'
 elif not error and not is_map and photo_saved_fact(r) is not True:
  reason=observation_reason(r)
  if reason:recommendation=('检查目标遮挡、识别画面和图像数据时效，再决定是否重新搜索。' if r.get('search_recognition_mode')=='two_frame_class' else '检查目标遮挡、识别画面和深度状态，再决定是否重新搜索。')
 if not final:next_step='任务进行中，请观察任务事件；需要停止时使用取消任务或现场急停。'
 elif (not isinstance(r.get('cleanup_errors',[]),list) or r.get('cleanup_errors')) and task.get('operator_stop_ack') is not True:next_step='清理或导航取消未确认；检查原始错误、导航目标及现场停车，确认结束后再解除占用。'
 elif r.get('stopped_verified') is not True and task.get('operator_stop_ack') is True:next_step='已记录人工停车确认，原任务仍未通过自动停车验收；新任务需重新检查定位和设备。'
 elif r.get('stopped_verified') is not True:next_step='先在现场确认车辆停止；不要重复提交任务。'
 elif failure['code']=='BASE_FAULT':next_step='保持停车，检查轮子、线缆与动力，保留日志；不会自动清故障。'
 elif error:next_step=recommendation or failure['message']+'。先排查原始原因，不要连续重试。'
 elif r.get('returned') is not True:next_step='返航未完成，先核对当前位置、地图和通道；不要把当前位置当作原起点。'
 elif is_map and r.get('saved') is not True:next_step='地图未确认保存成功，请保留任务日志并检查磁盘与保存记录；不能使用本轮地图定位。'
 elif is_map:next_step='地图已保存。车体未移动时可使用本轮地图定位，再核对RViz；部分地图不等于全覆盖。'
 elif recommendation:next_step=recommendation
 elif photo_saved_fact(r) is True and not r.get('capture_warning') and not reason:next_step='可查看本轮照片。新任务仍从当前定位重新搜索，不沿用历史目标坐标。'
 else:next_step='本轮未确认目标或照片；不代表场地中没有目标。可检查遮挡和识别画面，再决定是否重新搜索。'
 lifecycle={'cancel_requested':task.get('cancel_requested') is True,'cancel_requested_unix_s':task.get('cancel_requested_unix_s'),'executor_finished_unix_s':task.get('finished_unix_s'),'interrupted_unix_s':task.get('interrupted_unix_s'),'interruption_reason':task.get('interruption_reason'),'operator_stop_ack':task.get('operator_stop_ack') is True,'operator_stop_ack_unix_s':task.get('operator_stop_ack_unix_s'),'automatic_stop_verified':r.get('stopped_verified') is True,'cancel_request_is_stop_proof':False}
 mapping_reason=raw.get('mapping_finish_reason')
 return {'checks':checks,'next_step':next_step,'failure':failure,'explanation':reason,'raw_error':error,'mapping_finish_reason':mapping_reason,'mapping_finish_description':FINISH_REASONS.get(mapping_reason,mapping_reason),'historical':final,'automatic_retry':False,'lifecycle':lifecycle}
