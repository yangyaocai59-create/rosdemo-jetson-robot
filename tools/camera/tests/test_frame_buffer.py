import sys,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from frame_buffer import FrameBuffer

class FrameHandoff(unittest.TestCase):
    def test_latest_rgb_selected_and_never_replayed(self):
        b=FrameBuffer()
        b.receive(10,'color','old');b.receive(11,'color','new')
        b.receive(10,'depth','old-depth')
        stamp,frame=b.take_latest(0)
        self.assertEqual((stamp,frame),(11,{'color':'new'}))
        self.assertIsNone(b.depth_for(11))
        self.assertIsNone(b.take_latest(0))
        b.receive(10,'color','delayed-old')
        self.assertIsNone(b.take_latest(0))

    def test_depth_can_arrive_while_waiting(self):
        b=FrameBuffer();b.receive(20,'color','rgb')
        result=[];worker=threading.Thread(target=lambda:result.append(b.take_latest(.5)))
        worker.start();b.receive(20,'depth','depth');worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result,[(20,{'color':'rgb','depth':'depth'})])

    def test_missing_depth_falls_back_without_unbounded_wait(self):
        b=FrameBuffer();b.receive(20,'color','rgb')
        started=time.monotonic();stamp,frame=b.take_latest(.01)
        self.assertLess(time.monotonic()-started,.5)
        self.assertEqual((stamp,frame),(20,{'color':'rgb'}))
        b.receive(21,'depth','wrong-depth')
        self.assertIsNone(b.depth_for(20))
        b.receive(20,'depth','late-exact-depth')
        self.assertEqual(b.depth_for(20),'late-exact-depth')

    def test_memory_bounded_even_without_color(self):
        b=FrameBuffer(capacity=3)
        for stamp in range(1,100):b.receive(stamp,'depth',stamp)
        self.assertEqual(len(b.frames),3)
        self.assertIsNone(b.take_latest(0))
        b.receive(99,'color','new')
        self.assertEqual(b.take_latest(0),(99,{'depth':99,'color':'new'}))

    def test_duplicate_stamp_conflicts_do_not_replace_sources(self):
        b=FrameBuffer(capacity=2)
        b.receive(20,'color','rgb');b.receive(20,'depth','depth')
        self.assertEqual(b.take_latest(0),(20,{'color':'rgb','depth':'depth'}))
        self.assertTrue(b.receive(20,'depth','depth'))
        self.assertFalse(b.receive(20,'depth','other-depth'))
        self.assertIsNone(b.depth_for(20))
        self.assertTrue(b.color_is_unambiguous(20))
        # Even eviction during inference must not erase the collision history.
        b.receive(21,'color','next');b.receive(22,'color','later')
        self.assertFalse(b.receive(20,'color','other-rgb'))
        self.assertFalse(b.color_is_unambiguous(20))

    def test_byte_limit_includes_active_frame_after_cache_eviction(self):
        b=FrameBuffer(capacity=1,max_bytes=12)
        image=lambda n:SimpleNamespace(data=bytes(n))
        self.assertTrue(b.receive(20,'color',image(8)))
        self.assertEqual(b.take_latest(0)[0],20)
        # The active frame survives count-based cache eviction, so it must
        # still be charged even when absent from b.frames.
        self.assertTrue(b.receive(21,'color',image(4)))
        self.assertNotIn(20,b.frames)
        self.assertEqual(b._retained_bytes(),12)
        self.assertFalse(b.receive(20,'depth',image(5)))
        self.assertIsNone(b.depth_for(20))
        self.assertTrue(b.color_is_unambiguous(20))
        self.assertLessEqual(b._retained_bytes(),12)
        self.assertTrue(b.receive(20,'depth',image(4)))
        self.assertEqual(b._retained_bytes(),12)

    def test_byte_limit_rejects_oversize_and_drops_queued_oldest(self):
        b=FrameBuffer(capacity=6,max_bytes=10)
        image=lambda n:SimpleNamespace(data=bytes(n))
        self.assertFalse(b.receive(10,'color',image(11)))
        self.assertIsNone(b.take_latest(0))
        self.assertTrue(b.receive(11,'color',image(6)))
        self.assertTrue(b.receive(12,'color',image(6)))
        self.assertNotIn(11,b.frames)
        self.assertEqual(b.take_latest(0)[0],12)
        self.assertLessEqual(b._retained_bytes(),10)

    def test_conflicting_active_duplicate_never_passes_byte_limit_as_consistent(self):
        b=FrameBuffer(max_bytes=8)
        self.assertTrue(b.receive(20,'color',SimpleNamespace(data=b'12345678')))
        b.take_latest(0)
        self.assertFalse(b.receive(20,'color',SimpleNamespace(data=b'other')))
        self.assertFalse(b.color_is_unambiguous(20))

if __name__=='__main__':unittest.main()
