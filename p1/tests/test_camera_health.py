"""Replay only observed diagnostic app lifetimes, no USB or images."""
import json,sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_health as h
import camera_cycles

class CameraHealth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc=json.loads((h.ROOT/'evidence/p1/ios-96.json').read_bytes())
        cls.d=h.PRIVATE/'runs'/doc['run'];cls.cam=doc['camera_cycles']
        cls.row=cls.cam['cycles'][0]
        cls.t=next(s for block in h.sequences(sorted(cls.d.glob('live-*.log')))
                   if h.live.single(s:=block.decode(errors='replace').replace('\r',''),cls.row))
        cls.rows=[x for x in h.events(cls.t) if x['id']==1]
    def test_real_camera(self):
        result=h.replay(self.d,self.cam)
        self.assertEqual(result['main_ticks'],2445)
        self.assertEqual(sum(m['presentation_layer'] for m in result['cycles']),532)
        self.assertEqual(result['main_ge250_ms'],0)
        self.assertEqual(result['missing_after_first'],0)
        self.assertEqual(result['cycles'][0]['constructor_to_activation_ms'],1778.742)
        self.assertTrue(result['repeated_presentation'])
        self.assertFalse(result['camera_layer_pixels_measured'])
    def test_invalid_health_samples(self):
        h.lifetime(self.rows)
        for key in ('ticks','us','max','id','pid','presented','first','running','visible','stalls','capped'):
            with self.subTest(key=key):
                bad=[dict(row) for row in self.rows]
                bad[2][key]+=10000000
                with self.assertRaises(RuntimeError):h.lifetime(bad)
        for rows in [self.rows[1:],self.rows[:-1],self.rows[:3]+self.rows[4:],self.rows[:1]+self.rows[2:]]:
            with self.assertRaises(RuntimeError):h.lifetime(rows)
        with self.assertRaises(RuntimeError):h.events(self.t.replace(' missed=',' miss=',1))
    def test_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'rc.jobs'
            for delay in (5,30):
                f.write_bytes(h.timed_jobs(delay))
                camera_cycles.verify(f)
                for old,new in [(b'cam-clock open',b'cam-clock close'),(b'rwtouch wait 18',b'rwtouch wait 20'),
                                (b'cam-clock close',b'cam-clock close\n/redwood/bin/other')]:
                    f.write_bytes(h.timed_jobs(delay).replace(old,new,1))
                    with self.assertRaises(RuntimeError):camera_cycles.verify(f)
            with self.assertRaises(RuntimeError):h.timed_jobs(0)
    def test_missing_clock(self):
        for marker in ('p1camclock: open us=1','p1camclock: open us=1\np1camclock: close us=2'):
            with self.assertRaises(RuntimeError):
                h.cycle(self.t.replace(h.live.LAUNCH,marker+'\n'+h.live.LAUNCH,1),self.row)
    def test_rapid_preset(self):
        raw=h.timed_jobs('rapid')
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'rc.jobs';f.write_bytes(raw);camera_cycles.verify(f)
            lines=raw.decode().splitlines()
            self.assertEqual([int(x.split()[-1]) for x in lines if 'rwtouch wait' in x and not 'swipe' in x],
                             [5,6,2,6,1,35,12])
            self.assertEqual([x for x in lines if 'rwtouch wait' not in x],
                             [x for x in h.timed_jobs(5).decode().splitlines() if 'rwtouch wait' not in x])
            for old,new in [(b'wait 1\n',b'wait 0\n'),(b'wait 2\n',b'wait 1\n'),(b'wait 35',b'tap 0.5 0.5')]:
                f.write_bytes(raw.replace(old,new,1))
                with self.assertRaises(RuntimeError):camera_cycles.verify(f)
    def test_interleaved_af_readback(self):
        doc=json.loads((h.ROOT/'evidence/p1/ios-104.json').read_bytes())
        d=h.PRIVATE/'runs'/doc['run'];row=doc['camera_cycles']['cycles'][1]
        t=next(s for b in h.sequences(sorted(d.glob('live-*.log')))
               if h.live.single(s:=b.decode(errors='replace').replace('\r',''),row))
        m=h.AF_INTERRUPTION.search(t)
        self.assertIsNotNone(m)
        key,summary=h.cycle(t,row)
        self.assertEqual(summary['interleaved_lens_readbacks'],
            [dict(event='ready',session=3,dac=204,effective_frame=7)])
        self.assertEqual(summary['request_to_preview_ms'],778.751)
        for old,new in [('actual=204','actual=205'),('success=1','success=0'),('session=3','session=4'),
                        ('effective-frame=7','effective-frame=0'),(' stalls=0',' stalls=1'),
                        ('late=0','late='),(' stalls=0',' other=1 stalls=0')]:
            change=m.group().replace(old,new)
            self.assertNotEqual(change,m.group())
            with self.subTest(old=old),self.assertRaises(RuntimeError):h.cycle(t.replace(m.group(),change,1),row)
    def test_real_timed_opens(self):
        doc=json.loads((h.ROOT/'evidence/p1/ios-97.json').read_bytes())
        ref=json.loads((h.ROOT/'evidence/p1/camera-health-97.json').read_bytes())
        d=h.PRIVATE/'runs'/doc['run']
        report=h.replay(d,doc['camera_cycles'])
        self.assertEqual(report,{k:ref[k] for k in report})
        self.assertEqual(report['main_ticks'],2483)
        self.assertEqual([r['request_to_preview_ms'] for r in report['cycles']],[1025.155,725.033,838.855])
        self.assertTrue(ref['same_kernel'] and ref['production_components_equal'])
        self.assertEqual([r['gaps_ge250_ms'] for r in doc['camera_cycles']['cycles']],[1,0,0])
