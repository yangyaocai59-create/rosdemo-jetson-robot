"""Typed executor errors; no retry or motion policy is encoded here."""
class TaskError(RuntimeError):
    def __init__(self, code, reason, message, module):
        super().__init__(message)
        self.detail={'schema_version':1,'code':code,'reason':reason,'module':module}

def capture_error(reason,message):
    return TaskError('CAPTURE_FAILED',reason,message,'capture')

def require(condition,reason,message,*,code='SAFETY_GATE',module='safety'):
    """Runtime precondition, retained under Python -O (unlike assert)."""
    if not condition:
        raise TaskError(code,reason,str(message),module)

TYPED_FAILURES={
    'CAPTURE_FAILED':('capture','explicit_recovery','照片未通过验收，保留诊断后重新确认'),
    'VISION_UNAVAILABLE':('perception','after_fresh_data','识别数据中断，保持停车并检查相机'),
    'LOCALIZATION_OR_MAP':('localization','after_localization_check','定位数据无效，保持停车并核对地图'),
    'NAVIGATION_FAILED':('navigation','manual','导航未完成，检查现场和导航记录'),
    'RETURN_FAILED':('navigation','explicit_recovery','返航未完成，核对当前位置及通道'),
    'SAFETY_GATE':('safety','manual','安全门控停止任务，保持停车并核对原始原因'),
    'CANCEL_FAILED':('safety','manual','导航取消未确认，检查停止证据与现场状态'),
    'BASE_FAULT':('base','manual','底盘故障，保持停车；核查动力和轮子后处理'),
}

# Operator guidance only. These descriptions never grant recovery/motion.
TYPED_REASON_MESSAGES={
    ('CANCEL_FAILED','NAVIGATION_TRANSPORT_CLOSED'):'导航客户端已关闭，拒绝新操作；核对任务、设备和停车状态后重新准备服务',
    ('CANCEL_FAILED','NAVIGATION_FUTURE_INVALID'):'导航接口没有返回合法异步回执；保持停车并核对提交及清理记录，不重复发目标',
    ('CANCEL_FAILED','NAVIGATION_FUTURE_PENDING'):'导航回执尚未完成；保留本轮目标并等待取消和清理结果',
    ('CANCEL_FAILED','NAVIGATION_UUID_INVALID'):'本轮导航目标编号无效，未发送该目标；检查软件版本与目标身份生成',
    ('CANCEL_FAILED','NAVIGATION_ACCEPTANCE_IDENTITY_INVALID'):'导航接收回执与本轮目标身份不符或不可核验；不能认定已拒绝，检查清理及停车证据',
    ('CANCEL_FAILED','NAVIGATION_HANDLE_IDENTITY_INVALID'):'导航句柄不属于当前调用或编号已变化；拒绝沿用，检查当前任务及取消记录',
    ('CANCEL_FAILED','NAVIGATION_RESULT_IDENTITY_INVALID'):'导航终态与本轮目标记录冲突；不能确认完成，检查取消及现场停车',
    ('NAVIGATION_FAILED','GOAL_SUBMISSION_UNCERTAIN'):'导航提交结果未知；保持停车并核对本轮目标和清理记录，不重复发送新目标',
    ('NAVIGATION_FAILED','GOAL_ACCEPTANCE_INVALID'):'导航接收回执无效，不能认定目标被拒绝；检查本轮取消与停车证据',
    ('CANCEL_FAILED','NAVIGATION_GOAL_UNRESOLVED'):'上一导航目标仍未确认结束，已拒绝新目标；核对取消、终态和车轮停止证据',
    ('CANCEL_FAILED','NAVIGATION_RESULT_INVALID'):'导航没有返回合法终态，不能认定已完成；保留目标进行清理并核对现场停车',
    ('LOCALIZATION_OR_MAP','LOCALIZATION_SESSION_INVALID'):'定位发布端与本轮检查不一致或不可确认；保持停车，重新准备定位并在RViz核对后发起新任务',
    ('LOCALIZATION_OR_MAP','MAP_BUNDLE_CHANGED'):'地图完整文件版本已变化或无法校验；保留记录，重新选择有效地图并恢复定位',
    ('LOCALIZATION_OR_MAP','RETURN_MAP_IDENTITY_UNCONFIRMED'):'返航前无法确认本轮地图版本；保持停车，先核对地图与当前位置',
    ('LOCALIZATION_OR_MAP','MAP_CONFIGURATION_MISMATCH'):'定位使用的地图或运行模式与任务配置不同；保持停车，重新准备所选地图',
    ('LOCALIZATION_OR_MAP','ROBOT_MOVED_DURING_PREPARATION'):'准备期间检测到位置变化；保持停车，核对实车和RViz位置后重新发起任务',
    ('NAVIGATION_FAILED','SEARCH_PLANNING_TIMEOUT'):'静态搜索路线准备超时，未进入本轮行驶；检查地图大小、可通行区域和系统负载后重新准备',
    ('NAVIGATION_FAILED','NO_SAFE_SEARCH_STATIONS'):'当前地图范围内没有安全可达的观察位置；检查起点、边界和障碍，不自动缩小安全留距',
    ('SAFETY_GATE','VELOCITY_PUBLISHER_CONFLICT'):'检测到非预期速度发布者；保持停车，正常退出重复控制程序后重新检查',
    ('SAFETY_GATE','MANUAL_CONTROL_CONFLICT'):'遥控或其他控制入口仍在发布；保持停车，退出该入口后重新检查',
}

def supervisor_error(state):
    """Use producer codes when available; preserve old text for old stacks."""
    message='Independent supervisor stopped: '+str(state)
    code=state.get('ready_error_code')
    if state.get('status_schema_version')==2 and isinstance(code,str):
        if code=='BASE_FAULT':return TaskError('BASE_FAULT',code,message,'base')
        if code!='NONE':return TaskError('SAFETY_GATE',code,message,'safety')
        return TaskError('SAFETY_GATE','SUPERVISOR_DISABLED',message,'safety')
    return RuntimeError(message)
