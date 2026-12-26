"""Replay timed starts and reject partially reported DW9763 moves."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_motion as m

class MotionReplay(unittest.TestCase):
    def test_reference_and_first_device_run(self):
        d=json.loads((m.ROOT/'evidence/p1/camera-motion-99-100.json').read_bytes())
        self.assertEqual(m.read(99),d['baseline'])
        self.assertEqual(m.read(100),d['trial'])
        self.assertEqual(d['baseline']['root_sha256'],d['trial']['root_sha256'])
        self.assertEqual(d['third_read_wait_change_ms'],-134)
        self.assertFalse(d['optical_quality_measured'])
        for r in d['trial']['cycles']:
            self.assertTrue(r['third_read_before_move_complete'] and r['verified_park'])
            self.assertEqual((r['dma_during_move'],r['steps'],r['effective_frame']),(2,12,9))
    def test_unreliable_motion(self):
        doc=json.loads((m.ROOT/'evidence/p1/ios-100.json').read_bytes())
        d=m.PRIVATE/'runs'/doc['run'];row=doc['camera_cycles']['cycles'][0]
        log=next(t for part in m.cam.sequences(sorted(d.glob('live-*')))
                 if m.live.single(t:=part.decode(errors='replace').replace('\r',''),row))
        for old,new in [('from=180 to=564 steps=12','from=180 to=564 steps=11'),
                        ('steps=12 begin=5 end=7','steps=12 begin=5 end=6'),
                        ('ramp session=2','ramp session=4'),('ramp session=2','lost=2'),
                        ('actual=564 success=1 effective-frame=9','actual=565 success=1 effective-frame=9'),
                        ('ms=159 longest=13 ok=1','ms=159 longest=13 ok=0')]:
            pos=log.index(m.live.BEGIN+'1')
            self.assertIn(old,log[pos:])
            with self.subTest(old=old),self.assertRaises(RuntimeError):
                m.cycle(log[:pos]+log[pos:].replace(old,new,1),row,True)
        with self.assertRaises(RuntimeError):m.cycle(log,row,False)
