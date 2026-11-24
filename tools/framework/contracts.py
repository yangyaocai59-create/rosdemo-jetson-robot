"""Task skills and typed outcomes; model proposals never carry executable code."""
import math
from framework.policy import target_name
SKILLS={
 'map_room':{'description':'建立当前房间地图并返航','requires':['base','lidar'],'motion':True,'steps':['check_inputs','map_and_explore','save_map','return_and_verify_stop']},
 'find_object':{'description':'重新搜索指定物体，确认拍照并返航','requires':['base','lidar','localization','vision'],'motion':True,'steps':['check_inputs','plan_fresh_views','navigate_and_observe','confirm_target','capture','return_and_verify_stop'], 'legacy_step_aliases':{'center_and_confirm':'confirm_target'}},
 'resume_search':{'description':'核对原任务地图与出发点后重新搜索','requires':['previous_task','base','lidar','localization','vision'],'motion':True},
 'return_home':{'description':'核对原任务后仅返航','requires':['previous_task','base','lidar','localization'],'motion':True},
 'status':{'description':'读取当前状态','motion':False},'cancel':{'description':'请求停止当前任务并核对停车','motion':False}}
# These are descriptions of existing adapters, not newly implemented ROS actions.
for name,skill in SKILLS.items():
 skill.update(interface='http_process_adapter',ros_action_server=False,
              automatic_retry=False,dependencies_are_not_live_readiness=True)
 skill.setdefault('requires',[])
 skill['required_mode']={'map_room':'mapping','find_object':'search','resume_search':'search','return_home':'localization'}.get(name)
 skill['cancellation']={'request_supported':bool(skill['motion']),
                        'request_is_not_stop_confirmation':True,
                        'terminal_stop_evidence':'stopped_verified'}
 skill['result_contract']='task_result_v1' if skill['motion'] else 'read_or_cancel_ack'
 skill['historical_object_positions_used']=False
def proposal(action,target=None):
 if action=='find_bottle':action='find_object';target='bottle'
 if action not in SKILLS:raise ValueError('未知技能；不会执行任意代码或速度指令')
 p={'schema_version':1,'skill':action,'requires_confirmation':action!='status','motion_submitted':False,'steps':SKILLS[action].get('steps',[])}
 if action=='find_object':p['target']=target;target_name(target)
 return p

def classify(error,phase=None,stopped=False):
 text=str(error or '');low=text.lower()
 if stopped is not True:return dict(code='STOP_UNVERIFIED',retry='manual',return_allowed=False,message='停车状态未确认，请现场检查')
 if not text:return dict(code='NONE',retry='none',return_allowed=False,message='无错误')
 if 'health_manager' in low or 'base fault' in low:return dict(code='BASE_FAULT',retry='manual',return_allowed=False,message='底盘故障，保持停车；核查动力和轮子后处理')
 if 'operator interrupted' in low:return dict(code='CANCELLED',retry='explicit_new_request',return_allowed=False,message='用户已取消，保持停车')
 if 'camera' in low or 'detection' in low:return dict(code='VISION_UNAVAILABLE',retry='after_fresh_data',return_allowed=False,message='识别数据未就绪或中断，恢复数据后再确认任务')
 if any(w in low for w in ('pose','transform','localization','map identity','map changed')):return dict(code='LOCALIZATION_OR_MAP',retry='after_localization_check',return_allowed=False,message='核对地图和定位，当前保持停车')
 if 'supervisor' in low:return dict(code='SAFETY_GATE',retry='manual',return_allowed=False,message='安全门控停止任务，查看原始原因')
 if phase=='return':return dict(code='RETURN_FAILED',retry='explicit_recovery',return_allowed=False,message='返航未完成，检查现场与定位后选择恢复')
 if 'capture' in low or 'photo' in low:return dict(code='CAPTURE_FAILED',retry='explicit_recovery',return_allowed=False,message='照片未通过验收，保留诊断后重新确认')
 return dict(code='TASK_FAILED',retry='manual',return_allowed=False,message='任务失败，查看原始错误；不会自动重试')
