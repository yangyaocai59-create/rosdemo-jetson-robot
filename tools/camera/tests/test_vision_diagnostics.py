import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vision_metrics import VisionMetrics
from preview_cache import PreviewCache, frame_key


class DiagnosticsTests(unittest.TestCase):
    def test_window_expiry_and_bounded_storage(self):
        now = [0.0]
        metrics = VisionMetrics(window_s=10, capacity=3, clock=lambda: now[0])
        for i in range(5):
            now[0] = float(i)
            metrics.record('color', source_age_s=-.01)
        data = metrics.snapshot()['streams']['color']
        self.assertEqual(data['total_count'], 5)
        self.assertEqual(data['window_count'], 3)
        self.assertEqual(data['rate_hz'], 1)
        self.assertEqual(data['source_age_s']['p50'], -.01)
        now[0] = 20
        data = metrics.snapshot()['streams']['color']
        self.assertEqual(data['window_count'], 0)
        self.assertEqual(data['rate_hz'], 0)
        self.assertEqual(data['last_receive_age_s'], 16)

    def test_match_is_not_assumed_from_color_rate(self):
        metrics = VisionMetrics()
        metrics.record('result', depth_matched=True, inference_s=.03)
        metrics.record('result', depth_matched=False, inference_s=.04)
        metrics.record('rejected_source_age')
        data = metrics.snapshot()
        self.assertEqual(data['streams']['result']['depth_matched_count'], 1)
        self.assertEqual(data['counters']['rejected_source_age'], 1)

    def test_diagnostics_distinguish_data_detection_and_depth(self):
        now = [0.0]
        m = VisionMetrics(window_s=2, clock=lambda: now[0])
        self.assertIn('COLOR_INPUT_MISSING_OR_STALE', m.snapshot()['diagnosis'])
        m.record('color');m.record('depth')
        self.assertIn('INFERENCE_RESULT_MISSING_OR_STALE', m.snapshot()['diagnosis'])
        m.record('result', inference_s=.2, detection_count=0, valid_depth_count=0)
        d=m.snapshot()['diagnosis']
        self.assertIn('NO_DETECTIONS_IN_WINDOW',d)
        self.assertIn('INFERENCE_SLOW_P95_OVER_150MS',d)
        now[0]=3; m.record('color');m.record('depth')
        m.record('result',inference_s=.04,detection_count=1,valid_depth_count=0)
        self.assertIn('DETECTIONS_WITHOUT_VALID_DEPTH',m.snapshot()['diagnosis'])
        now[0]=6;m.record('color');m.record('depth')
        m.record('result',inference_s=.04,detection_count=1,valid_depth_count=1)
        self.assertEqual(m.snapshot()['diagnosis'],[])

    def test_clients_share_cache_and_frame_expiry_invalidates_it(self):
        now = [0.0]
        cache = PreviewCache(clock=lambda: now[0])
        frames = {'color': (0., object())}
        render = lambda: b'jpeg'
        self.assertEqual(cache.get(frame_key(frames, now[0]), render), b'jpeg')
        cache.get(frame_key(frames, now[0]), render)
        self.assertEqual(cache.encodes, 1)
        # Camera stops: old JPEG must be replaced by a stale placeholder.
        now[0] = 2.1
        self.assertEqual(cache.get(frame_key(frames, now[0]), lambda: b'stale'), b'stale')
        self.assertEqual(cache.encodes, 2)

    def test_encode_rate_bounded_across_clients(self):
        now = [0.0]
        cache = PreviewCache(clock=lambda: now[0])
        cache.get('frame1', lambda: b'one')
        now[0] = .05
        self.assertEqual(cache.get('frame2', lambda: b'two'), b'one')
        now[0] = .21
        self.assertEqual(cache.get('frame2', lambda: b'two'), b'two')
        self.assertEqual(cache.encodes, 2)
