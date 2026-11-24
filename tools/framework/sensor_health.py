"""Project bounded probe evidence for display; never grants motion permission."""
import math
import time

# Display horizons mirror the existing probe. They are not controller settings.
STREAMS = {
    'state': ('安全门控', 1.6),
    'scan': ('雷达', 1.0),
    'wheels': ('轮反馈', 0.5),
    'camera': ('视觉识别', 1.0),
    'battery': ('电机母线反馈', 2.0),
}

# Detector-produced text is not trusted as arbitrary diagnostic-report content.
# Keep this list in sync with camera/vision_metrics.py; unknown text is omitted.
VISION_MESSAGES = frozenset({
    '检测器未收到新鲜彩色图像：检查相机驱动和本机传输。',
    '检测器未收到新鲜深度图像：检查深度流和本机传输。',
    '彩色图像仍有输入，但检测结果中断或过期：检查推理节点。',
    '近10秒识别及深度处理耗时P95超过150毫秒。',
    '近10秒没有检测框；可能没有目标或模型未识别到。',
    '近10秒有检测框，但没有取得有效目标深度。',
})

TIMING_FIELDS = ('receive_age_s','samples','sample_span_s','received_hz',
                 'max_receive_gap_s','last_source_stamp_ns','source_age_s',
                 'last_header_to_receive_s','max_header_to_receive_s',
                 'duplicate_source_stamps','regressed_source_stamps',
                 'missing_or_invalid_source_stamps')
VISION_FIELDS = ('rate_hz','last_receive_age_s','window_count',
                 'frames_with_detections','frames_with_valid_depth',
                 'frames_with_detections_but_no_depth')


def number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def safe_numbers(data, fields):
    """Expose numeric telemetry only, never arbitrary message payloads."""
    return {key: value for key in fields
            if (value := data.get(key)) is None or number(value)}


def age_sum(value, elapsed):
    if not number(value) or not number(elapsed):
        return None
    total = value + elapsed
    return total if number(total) else None


def vision_project(check, now):
    """Age on-demand evidence; never present old health as a live reading."""
    stamp = check.get('checked_unix_s')
    health = check.get('vision_health')
    if not isinstance(health, dict) or not number(stamp) or not number(now):
        return {'state':'unavailable','message':'尚无视觉健康检查记录'}
    elapsed = now-stamp
    receive = health.get('receive_age_s')
    if not number(elapsed) or elapsed < 0 or not number(receive) or receive < 0:
        return {'state':'unavailable','message':'视觉检查时间无效'}
    # The producer computes each stream's age at health-message creation,
    # not when our probe receives that message. Include the elapsed time since
    # receipt once, plus the observed source-to-receipt delay if ROS clocks
    # provide it. Even with a source stamp these are lower bounds: the source
    # stamp is assigned just after metrics.snapshot() and may itself be delayed.
    source = health.get('source_age_s')
    if source is not None and (not number(source) or source < 0):
        return {'state':'unavailable','message':'视觉健康消息来源时间无效，不能判断当前状态'}
    source_stamp_available = number(source)
    health_age_at_check = max(receive, source) if source_stamp_available else receive
    age = age_sum(health_age_at_check, elapsed)
    if age is None:
        return {'state':'unavailable','message':'视觉检查时间无效'}
    streams = health.get('streams') if isinstance(health.get('streams'),dict) else {}
    # Only small numeric summaries; do not export images or object positions.
    result = {}
    for key in ('color','depth','result'):
        data = streams.get(key) if isinstance(streams.get(key),dict) else {}
        result[key] = safe_numbers(data, VISION_FIELDS)
        last = data.get('last_receive_age_s')
        current_age = age_sum(last, age) if number(last) and last >= 0 else None
        result[key]['receive_age_s'] = round(current_age, 2) if current_age is not None else None
        result[key]['receipt_state'] = ('unavailable' if current_age is None
                                        else 'recent' if current_age <= 1.5 else 'stale')
    supplied_messages = health.get('diagnosis_messages')
    messages = [item for item in supplied_messages[:10] if isinstance(item,str) and item in VISION_MESSAGES] if isinstance(supplied_messages,list) else []
    messages_omitted = isinstance(supplied_messages,list) and len(messages) != len(supplied_messages)
    if age > 2:
        return {'state':'stale','receive_age_s':round(age,2),'age_is_lower_bound':True,'source_stamp_available':source_stamp_available,'last_sample':result,'diagnostic_messages_omitted':messages_omitted,
                'messages_at_check':messages,
                'message':'以下仅为上次检查记录，已过期；不能判断当前状态'}
    return {'state':'recent','receive_age_s':round(age,2),'age_is_lower_bound':True,'source_stamp_available':source_stamp_available,'streams':result,'diagnostic_messages_omitted':messages_omitted,
            'messages':messages,'message':'接收年龄是下限，不证明实际采集新鲜；每路需分别查看，不授予运动许可'}


def project(check=None, now=None):
    check = check if isinstance(check, dict) else {}
    now = time.time() if now is None else now
    stamp = check.get('checked_unix_s')
    elapsed = now - stamp if number(now) and number(stamp) else None
    valid_clock = number(elapsed) and elapsed >= 0
    recent = valid_clock and elapsed <= 5
    telemetry = check.get('telemetry')
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    rows = {}
    for key, (label, horizon) in STREAMS.items():
        data = telemetry.get(key)
        data = data if isinstance(data, dict) else {}
        received = data.get('receive_age_s')
        age = age_sum(received, elapsed) if valid_clock and number(received) and received >= 0 else None
        source = data.get('source_age_s')
        source_age = age_sum(source, elapsed) if valid_clock and number(source) else None
        # Never relabel a future source stamp as valid merely because time passed.
        source_state = 'unavailable'
        if number(source) and source_age is not None:
            source_state = 'future_at_check' if source < 0 else ('recent' if recent and source_age <= horizon else 'stale')
        receipt_state = 'unavailable'
        if age is not None:
            receipt_state = 'recent' if recent and age <= horizon else 'stale'
        rows[key] = {
            'label': label, 'receipt_state': receipt_state,
            'receive_age_s': round(age, 3) if age is not None else None,
            'source_state': source_state,
            'source_age_s': round(source_age, 3) if source_age is not None else None,
            'received_hz': data.get('received_hz') if number(data.get('received_hz')) else None,
            'display_horizon_s': horizon,
            'diagnostic': safe_numbers(data, TIMING_FIELDS),
        }
    return {
        'schema_version': 1, 'streams': rows,
        'vision': vision_project(check,now),
        'check_age_s': round(elapsed, 3) if number(elapsed) else None,
        'check_recent': recent, 'clock_valid': valid_clock,
        'monitoring': 'on_demand_probe', 'motion_permission': False,
        'note': '只显示最近一次检查证据；过期不等于设备故障，收到消息也不代表定位准确或任务可执行。',
    }
