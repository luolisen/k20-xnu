import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from camera_stop import StopGuard,LIVE,HEAD,RING
from snapshot import PRIVATE
class CameraStop(unittest.TestCase):
    def test_two_sensors_with_same_number(self):
        g=StopGuard()
        g.observe(b'raphael-front: session=1 start=1 persistent sensor/PHY, three slots\n'
                  b'raphael-camera: session=1 start=1,\n')
        self.assertEqual(len(g.sensors),2)
        g.observe(b'raphael-camera: session=1 end ok=1 stopped=1 cleanup=1 completed=82\n')
        self.assertTrue(g.busy)
        g.observe(b'raphael-front: session=1 end ok=1 stopped=1 cleanup=0 completed=22\n')
        self.assertTrue(g.busy)
        g.observe(b'raphael-front: session=1 end ok=1 stopped=1 cleanup=1 completed=22\n')
        self.assertFalse(g.busy)
    def test_numbered_join_and_rolled_sensor_end(self):
        g=StopGuard()
        g.observe(b'hakios: camera: Raphael stream start accepted: id=3 graph=0\n'
                  b'raphael-camera: session=7 start=1,\n')
        g.observe(b'raphael-camera: session=7 end ok=1 stopped=1 cleanup=1 completed=5\n')
        join=b'hakios: camera: Raphael stream stop complete: 51.02 ms, worker-joined=1'
        self.assertTrue(g.busy)
        for suffix in (b'',b' id=1',b' id=30',b' id=',b' id=3x'):
            g.observe(join+suffix+b'\n')
            self.assertTrue(g.busy)
        self.assertFalse(g.ready(join+b' id=3\n',50))
        self.assertTrue(g.ready(b'fresh',54))
        g.observe(b'raphael-camera: session=8 start=1,\n')
        for event in (b'7 end ok=1 stopped=1 cleanup=1',b'8 end ok=0 stopped=1 cleanup=1',
                      b'8 end ok=1 stopped=1 cleanup=0',b'8 end ok=1 stopped=1'):
            g.observe(b'raphael-camera: session='+event+b'\n')
            self.assertTrue(g.busy)

    def test_split_join_and_retained_contact(self):
        g=StopGuard()
        start=b'hakios: camera: Raphael stream start accepted: id=3 graph=0\n'
        join=b'hakios: camera: Raphael stream stop complete: 51.02 ms, worker-joined=1 id=3'
        g.observe(LIVE+start+join)
        self.assertTrue(g.busy)
        g.observe(LIVE+start+join+b'0\n')
        self.assertTrue(g.busy)
        g.observe(LIVE+start+join+b'0\n'+join+b'\n')
        self.assertFalse(g.busy)
        msg=b'2026-12-20 00:21:05.590560+0000 backboardd[18:2852] [TouchEvents] contact 1 presence: touching\n'
        head=msg.ljust(HEAD,b'\n')
        tail=(msg.replace(b'touching',b'none')+start).ljust(RING,b'\n')
        g.observe(LIVE+head+tail)
        self.assertEqual(g.contacts,set())
        g.observe(LIVE+head+b'x'*(RING-1)+b'\n')
        self.assertTrue(g.busy)
        self.assertEqual(g.contacts,set())

    def test_installed_warmup_rollover(self):
        d=PRIVATE/'runs/20261220T042829Z'
        if not (d/'live-0137.log').exists():self.skipTest('requires private installed run 71')
        g=StopGuard()
        a=(d/'live-0128.log').read_bytes();b=(d/'live-0137.log').read_bytes()
        self.assertIn(b'session=1 end ok=1 stopped=1',a)
        self.assertIn(b'session=1 start=1',b)
        self.assertNotIn(b'session=1 end ok=1 stopped=1',b)
        self.assertFalse(g.ready(a,128))
        self.assertTrue(g.ready(b,137))
        self.assertTrue(g.ready(b,141))
        fresh=StopGuard()
        fresh.observe(b)
        self.assertTrue(fresh.busy)

    def test_wait_for_frame_shutdown(self):
        guard=StopGuard()
        for start in (b'raphael-camera: session=2 start=1,',b'hakios: camera: stream: frames begin (format 0)',
                      b'hakios: camera: Raphael frame timing: sequence=555 read=4 graph=1 delivered=42'):
            self.assertFalse(guard.ready(start,5))
            self.assertFalse(guard.ready(b'rolling logs',60))
            self.assertFalse(guard.ready(b'raphael-camera: session=2 end ok=1 stopped=1 cleanup=1',61))
            self.assertFalse(guard.ready(b'ready',62))
            self.assertTrue(guard.ready(b'ready',65))
    def test_contact_between_samples(self):
        g=StopGuard()
        msg=b'2026-12-20 00:21:05.590560+0000 backboardd[18:2852] [TouchEvents] contact 1 presence: touching'
        self.assertFalse(g.ready(b'idle',1))
        self.assertFalse(g.ready(msg,6))
        self.assertFalse(g.ready(msg,9))
        self.assertFalse(g.ready(msg,10))
        self.assertFalse(g.ready(b'rolled',11))
        up=msg.replace(b'touching',b'none')
        self.assertFalse(g.ready(up,12))
        self.assertTrue(g.ready(up,16))
        self.assertFalse(g.ready(b'',17))
    def test_open_before_request_survives_rollover(self):
        g=StopGuard()
        g.observe(b'raphael-camera: session=2 start=1,')
        self.assertFalse(g.ready(b'log rotated',5))
        self.assertFalse(g.ready(b'log rotated',60))
        g.observe(b'raphael-camera: session=2 end ok=1 stopped=1 cleanup=1')
        self.assertFalse(g.ready(b'fresh',61))
        self.assertTrue(g.ready(b'fresh',65))
    def test_captured_mid_preview(self):
        d=PRIVATE/'runs/20261220T001341Z'
        if not (d/'live-0429.log').exists():self.skipTest('requires private installed run 30')
        g=StopGuard()
        self.assertFalse(g.ready((d/'live-0408.log').read_bytes(),0))
        self.assertFalse(g.ready((d/'live-0429.log').read_bytes(),21))
        self.assertTrue(g.busy)
        self.assertFalse(g.ready((d/'live-0429.log').read_bytes(),60))
    def test_launch_before_first_frame(self):
        g=StopGuard()
        msg=b'com.apple.xpc.launchd|2026-12-20 00:20:59.428386 (user/501/UIKitApplication:com.apple.camera[2f64][rb-legacy] [180]) <Notice>: Successfully spawned Camera[180]'
        self.assertFalse(g.ready(b'idle',1))
        self.assertFalse(g.ready(msg,7))
        self.assertFalse(g.ready(msg,9))
