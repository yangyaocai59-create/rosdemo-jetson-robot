"""Malformed input must not revive an old target or crash search policy."""
import ast
import copy
import collections
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as S

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import (detection_frame_valid,valid_object,object_candidate,
                           repeated_object,append_live_detection,latest_frame)
from two_frame_confirmation import TwoFrameConfirmer, _envelope_valid


class DetectionContract(unittest.TestCase):
    def frame(self,stamp=10_000_000_000):
        return {'status':'ok','stamp_ns':stamp,'objects':[{'label':'bottle',
                'confidence':.8,'depth_z_m':.8,'box_xyxy':[200,100,250,200]}]}

    def test_malformed_payloads_fail_closed_without_exceptions(self):
        cases=[None,[],dict(self.frame(),objects=None),dict(self.frame(),objects=[None]),
               dict(self.frame(),stamp_ns=True),dict(self.frame(),image_width=True),
               dict(self.frame(),image_height='480')]
        for key,values in [('confidence',[True,'0.9',float('inf'),float('nan'),1.1]),
                           ('depth_z_m',[True,'1.0',float('nan')]),
                           ('box_xyxy',[False,'bad',[True,100,250,200]])]:
            for value in values:
                frame=self.frame();frame['objects'][0][key]=value;cases.append(frame)
        for frame in cases:
            with self.subTest(frame=frame):
                self.assertFalse(detection_frame_valid(frame))
                self.assertIsNone(valid_object(frame,10_000_000_000))
                self.assertIsNone(object_candidate(frame,10_000_000_000))
                history=[self.frame()]
                self.assertFalse(append_live_detection(history,frame,10_000_000_000,0))
                self.assertEqual(history,[])

    def test_empty_and_weak_depthless_frames_keep_their_meaning(self):
        empty=dict(self.frame(),objects=[])
        self.assertTrue(detection_frame_valid(empty))
        self.assertIsNone(object_candidate(empty,10_000_000_000))
        weak=self.frame();weak['objects'][0].update(confidence=.01,depth_z_m=None)
        self.assertIsNotNone(object_candidate(weak,10_000_000_000))
        self.assertIsNone(valid_object(weak,10_000_000_000))

    def test_newest_invalid_frame_does_not_expose_older_positive(self):
        frames=[self.frame(10_000_000_000+i*100_000_000) for i in range(3)]
        broken=self.frame(10_300_000_000);broken['objects'][0]['confidence']=float('inf')
        frames.append(broken)
        self.assertIs(latest_frame(frames,10_300_000_000),broken)
        self.assertFalse(repeated_object(frames,10_300_000_000))

    def test_actual_receiver_invalidates_then_rejects_late_old_positive(self):
        source=Path(__file__).resolve().parents[1]/'run_object_search.py'
        tree=ast.parse(source.read_text())
        fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='detect')
        clock=[10_000_000_000]
        ns={'json':json,'visual_mode':False,'recognition_reasons':collections.Counter(),
            'confirmer':S(clear_pending=lambda *_:None),'detection_frame_valid':detection_frame_valid,
            'append_live_detection':append_live_detection,'observations':[],
            'detection_not_before':[0],'camera_received':[0],
            'time':S(monotonic=lambda:100),
            'n':S(get_clock=lambda:S(now=lambda:S(nanoseconds=clock[0])))}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),str(source),'exec'),ns)
        def send(frame):ns['detect'](S(data=json.dumps(frame)))
        send(self.frame());self.assertEqual(len(ns['observations']),1)
        clock[0]+=100_000_000
        send(dict(self.frame(clock[0]),objects=[None]))
        self.assertEqual(ns['observations'],[])
        send(self.frame())
        self.assertEqual(ns['observations'],[])
        send(self.frame(clock[0]))
        self.assertEqual(len(ns['observations']),1)

    def test_actual_visual_receiver_sees_clock_rollback_on_future_frame(self):
        source=Path(__file__).resolve().parents[1]/'run_object_search.py'
        tree=ast.parse(source.read_text())
        fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='detect')
        clock=[10_000_000_000]
        confirmer=TwoFrameConfirmer('bottle')
        confirmer.reset('task', clock[0])
        ns={'json':json, 'visual_mode':True, 'recognition_reasons':collections.Counter(),
            'confirmer':confirmer, '_envelope_valid':_envelope_valid,
            'observations':[], 'detection_not_before':[clock[0]], 'camera_received':[0],
            'active':True, 'phase':'search', 'confirmation':[None],
            'a':S(target='bottle'),
            'time':S(monotonic=lambda:100),
            'n':S(get_clock=lambda:S(now=lambda:S(nanoseconds=clock[0])),record=lambda *_:None)}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),str(source),'exec'),ns)
        def send(stamp):ns['detect'](S(data=json.dumps(self.frame(stamp))))
        send(clock[0]);self.assertEqual(confirmer.candidate_count,1)
        clock[0]-=1;send(clock[0]+1)
        self.assertEqual(confirmer.last_reason,'CLOCK_REGRESSED')
        clock[0]+=100;send(clock[0])
        self.assertIsNone(ns['confirmation'][0])
        self.assertEqual(confirmer.last_reason,'CLOCK_REGRESSED')


if __name__=='__main__':unittest.main()
