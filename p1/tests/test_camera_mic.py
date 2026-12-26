"""Rear recording admission and independent MOV audio evidence."""
from pathlib import Path
import unittest,sys
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import ram,mic_service as mic
class Joint(unittest.TestCase):
    def test_rear_profile(self):
        s=ram.ios_args(0,7,Path('root-camfront.apfs'),'perf',False,0,5,3,False,False,3,0,False,2)
        required='cam_warmup=4 cam_front_session=1 p1_ui_guard=1 p1_camdiag=1 sound=4 sound_below=240 sound_gain=0 p1_av=1'
        args=ram.adaptive_args(s).replace('adsp=0','adsp=1').split()+required.split()
        mic.camera_args(args)
        mic.camera_args(args+['p1_slim=10'])
        with self.assertRaises(RuntimeError):mic.isolated(args)
        for k in required.split()+'cam=5 cam_session=1 cam_af=3 touch_lat=1 ufs_write=0 modem=0 adsp=1 power_policy=1'.split():
            with self.subTest(arg=k),self.assertRaises(RuntimeError):mic.camera_args([v for v in args if v!=k])
        for k in ('p1_slim=7','p1_av=2','mic=3','sound_gain=1','cam_front_motor=1','cam_front_probe=2',
                  'p1_bus=1','var_hfs=md2','cam_hall=10','p1_join=1','btr=9','ufs_write=1','p1_cycle=1','rec_mb=192'):
            with self.subTest(arg=k),self.assertRaises(RuntimeError):mic.camera_args(args+[k])
    def test_camera_delivery(self):
        import camera_mic as m
        b,=m.trap.read('20261220T152217Z')
        t=b.decode(errors='replace').replace('\r','')
        v=m.video.inspect(t)
        r=m.recording(t,v)
        self.assertTrue(r['audio_content_verified'])
        self.assertEqual((r['pcm']['rows'][0]['frames'],r['rail']['overlaps']),(213885,2))
        self.assertFalse(r['speech_quality_tested'])
        for x,y in [('first=0 bad=0','first=-1 bad=0'),('packets=211','packets=210'),
                    ('rate=44100 channels=1 span_us','rate=48000 channels=1 span_us'),
                    ('offset_us=0 gap_us=0','offset_us=500000 gap_us=0'),('gap_us=0 peak=1177','gap_us=3000 peak=1177'),
                    ('peak=1177 nonzero=211978','peak=0 nonzero=0'),('P1auddec: buffers=', 'P1auddec: dropped\nP1auddec: buffers=')]:
            with self.subTest(token=x):
                self.assertIn(x,t)
                self.assertFalse(m.recording(t.replace(x,y,1),v)['audio_content_verified'])
        for x,y in [('before=1 after=3','before=0 after=3'),('before=3 after=2','before=3 after=0'),
                    ('P1bob: owner=2 acquire=0','P1dropped: owner=2 acquire=0'),
                    ('filled=991680 taken=990208','filled=991680 taken=1000000'),
                    ('returned session=1 reusable=1','returned session=1 reusable=0')]:
            self.assertIn(x,t)
            with self.subTest(token=x),self.assertRaises(RuntimeError):
                m.recording(t.replace(x,y,1),v)
