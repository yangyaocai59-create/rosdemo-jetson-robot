"""Bounded diagnostics from the detector's own receive path, not a second camera subscriber."""
from collections import Counter, deque
import threading
import time

DIAGNOSIS_MESSAGES = {
    'COLOR_INPUT_MISSING_OR_STALE': '检测器未收到新鲜彩色图像：检查相机驱动和本机传输。',
    'DEPTH_INPUT_MISSING_OR_STALE': '检测器未收到新鲜深度图像：检查深度流和本机传输。',
    'INFERENCE_RESULT_MISSING_OR_STALE': '彩色图像仍有输入，但检测结果中断或过期：检查推理节点。',
    'INFERENCE_SLOW_P95_OVER_150MS': '近10秒识别及深度处理耗时P95超过150毫秒。',
    'NO_DETECTIONS_IN_WINDOW': '近10秒没有检测框；可能没有目标或模型未识别到。',
    'DETECTIONS_WITHOUT_VALID_DEPTH': '近10秒有检测框，但没有取得有效目标深度。',
}


class VisionMetrics:
    def __init__(self, window_s=10.0, capacity=512, clock=time.monotonic):
        self.clock = clock
        self.window_s = window_s
        self.lock = threading.Lock()
        self.events = {k: deque(maxlen=capacity) for k in ('color', 'depth', 'result')}
        self.counts = Counter()

    def record(self, kind, **values):
        with self.lock:
            self.counts[kind] += 1
            if kind in self.events:
                self.events[kind].append((self.clock(), values))

    def snapshot(self):
        now = self.clock()
        with self.lock:
            counts = dict(self.counts)
            events = {k: list(v) for k, v in self.events.items()}
        streams = {}
        for kind, history in events.items():
            recent = [(t, v) for t, v in history if now-t <= self.window_s]
            times = [t for t, _ in recent]
            elapsed = times[-1]-times[0] if len(times) > 1 else 0
            data = {'window_count': len(recent), 'total_count': counts.get(kind, 0),
                    'last_receive_age_s': now-history[-1][0] if history else None,
                    'rate_hz': (len(times)-1)/elapsed if elapsed else 0.0,
                    'max_gap_s': max((b-a for a, b in zip(times, times[1:])), default=None)}
            # Receive age uses monotonic time; source age uses the ROS image stamp.
            # Negative source age is retained so a clock problem remains visible.
            for field in ('source_age_s', 'inference_s'):
                values = sorted(v[field] for _, v in recent if field in v)
                if values:
                    data[field] = {'p50': values[len(values)//2],
                                   'p95': values[int(.95*(len(values)-1))], 'max': values[-1]}
            if kind == 'result':
                data['depth_matched_count'] = sum(v.get('depth_matched') is True for _, v in recent)
                data['frames_with_detections'] = sum(v.get('detection_count', 0)>0 for _, v in recent)
                data['frames_with_valid_depth'] = sum(v.get('valid_depth_count', 0)>0 for _, v in recent)
                data['frames_with_detections_but_no_depth'] = sum(v.get('detection_count', 0)>0 and v.get('valid_depth_count', 0)==0 for _, v in recent)
            streams[kind] = data
        diagnosis = []
        def fresh(kind):
            age = streams[kind]['last_receive_age_s']
            return age is not None and 0 <= age <= 1.5
        if not fresh('color'):
            diagnosis.append('COLOR_INPUT_MISSING_OR_STALE')
        if not fresh('depth'):
            diagnosis.append('DEPTH_INPUT_MISSING_OR_STALE')
        if fresh('color') and not fresh('result'):
            diagnosis.append('INFERENCE_RESULT_MISSING_OR_STALE')
        result = streams['result']
        if fresh('result'):
            if result.get('inference_s', {}).get('p95', 0) > .15:
                diagnosis.append('INFERENCE_SLOW_P95_OVER_150MS')
            if result['frames_with_detections'] == 0:
                diagnosis.append('NO_DETECTIONS_IN_WINDOW')
            elif result['frames_with_valid_depth'] == 0:
                diagnosis.append('DETECTIONS_WITHOUT_VALID_DEPTH')
        return {'schema_version': 1, 'window_s': self.window_s,
                'streams': streams, 'counters': counts, 'diagnosis': diagnosis,
                'diagnosis_messages': [DIAGNOSIS_MESSAGES[code] for code in diagnosis],
                'diagnosis_is_observational': True, 'motion_control': False}
