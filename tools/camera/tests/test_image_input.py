import ast
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as S

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frame_buffer import FrameBuffer
from image_validation import image_error
from search_policy import latest_frame,detection_frame_valid
from vision_metrics import VisionMetrics


def image(stamp=10_000_000_000, encoding='rgb8', step=8):
    return S(width=2, height=2, step=step, encoding=encoding, data=bytes(step*2),
             header=S(frame_id='camera', stamp=S(sec=stamp//10**9, nanosec=stamp%10**9)))


class ImageInput(unittest.TestCase):
    def test_padded_rows_and_depth_stride(self):
        self.assertIsNone(image_error(image(), 'rgb8'))
        self.assertIsNone(image_error(image(encoding='16UC1', step=6), '16UC1'))
        self.assertEqual(image_error(image(encoding='16UC1', step=5), '16UC1'), 'depth_stride')

    def test_malformed_buffers_rejected_before_numpy(self):
        for change in ({'width':0}, {'height':9000}, {'step':2}, {'data':b'bad'}):
            m=image();m.__dict__.update(change)
            self.assertIsNotNone(image_error(m,'rgb8'))

    def test_source_age(self):
        self.assertIsNone(image_error(image(),'rgb8',10_100_000_000))
        for now in (9_999_999_999,11_000_000_001):
            self.assertEqual(image_error(image(),'rgb8',now),'source_age')

    def test_empty_frame_and_nonnormalized_ros_time_are_rejected(self):
        m=image();m.header.frame_id=' '
        self.assertEqual(image_error(m,'rgb8',10_100_000_000),'frame_id')
        m=image();m.header.stamp.nanosec=1_000_000_000
        self.assertEqual(image_error(m,'rgb8',11_000_000_000),'source_time')

    def test_actual_receive_rejects_future_without_poisoning_buffer(self):
        tree=ast.parse((ROOT/'detect_objects.py').read_text())
        fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='receive')
        frames=FrameBuffer();metrics=VisionMetrics()
        ns={'frames':frames,'metrics':metrics,'image_error':image_error,
            'n':S(get_clock=lambda:S(now=lambda:S(nanoseconds=10_100_000_000)))}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'receive','exec'),ns)
        ns['receive'](image(stamp=100_000_000_000),'color')
        self.assertIsNone(frames.take_latest(0))
        ns['receive'](image(),'color')
        self.assertEqual(frames.take_latest(0)[0],10_000_000_000)
        self.assertEqual(metrics.snapshot()['counters']['rejected_color_source_age'],1)

    def test_capture_callback_empty_and_stale_invalidate_old_frame(self):
        tree=ast.parse((ROOT/'capture_object.py').read_text())
        fn=next(x for x in ast.walk(tree) if isinstance(x,ast.FunctionDef) and x.name=='on_detection')
        saved={};now=[10_100_000_000]
        ns={'json':json,'latest_frame':latest_frame,'detection_frame_valid':detection_frame_valid,'latest_detection':[None],
            'detection_after_ns':[0], 'put':lambda s,k,v:saved.update({s:v}),
            'node':S(get_clock=lambda:S(now=lambda:S(nanoseconds=now[0])))}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'capture','exec'),ns)
        def send(stamp,status='ok',objects=None):
            ns['on_detection'](S(data=json.dumps({'status':status,'stamp_ns':stamp,'objects':objects or []})))
        send(10_000_000_000,objects=[{'label':'bottle'}])
        send(10_050_000_000)
        send(10_000_000_000,objects=[{'label':'bottle'}])
        self.assertEqual(ns['latest_detection'][0]['stamp_ns'],10_050_000_000)
        self.assertFalse(ns['latest_detection'][0]['objects'])
        send(None,'stale')
        send(10_000_000_000,objects=[{'label':'bottle'}])
        self.assertIsNone(ns['latest_detection'][0])
        now[0]+=200_000_000
        send(now[0],objects=[{'label':'bottle'}])
        self.assertEqual(ns['latest_detection'][0]['stamp_ns'],now[0])


if __name__=='__main__':unittest.main()
