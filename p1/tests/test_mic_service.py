import sys,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import ram,mic_service as mic
from test_tavil_tx import build
class MicInput(unittest.TestCase):
    def test_stream_lifetimes(self):
        log=build('mic_service')
        self.assertIn('20 capture lifetimes passed',log)
        self.assertIn('44 timed callbacks, short stops and failures passed',log)
    def test_route_and_args(self):
        self.assertEqual(mic.inputs()['adc'],3)
        a=ram.ios_args(0,7,Path('root-audio.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)
        args=ram.adaptive_args(a).replace('adsp=0','adsp=1').split()+['sound=4','sound_below=240','sound_gain=0']
        mic.isolated(args)
        for v in args[-3:]:
            with self.assertRaises(RuntimeError):mic.isolated([s for s in args if s!=v])
        for bad in ['mic=4','mic=3','cam=5','cam_front_motor=1','btr=1','sound_gain=10','p1_join=1','ufs_write=1']:
            with self.assertRaises(RuntimeError):mic.isolated(args+[bad])
    def test_response(self):
        import copy
        b=[[5,2000,100,150] for _ in range(72)]
        for k in range(28,37):b[k]=[40,22000,30000,240]
        for k in range(43,52):b[k]=[32,18000,300,26000]
        self.assertTrue(mic.acoustic(b,1)['pattern'])
        self.assertFalse(mic.acoustic(b,2)['pattern'])
        self.assertFalse(mic.acoustic(b[:37],1)['pattern'])
        for k in range(28,37):b[k]=[32,18000,300,26000]
        self.assertFalse(mic.acoustic(b,1)['pattern'])
        self.assertFalse(mic.acoustic([[0,0,0,0]]*72,1)['pattern'])
        with self.assertRaises(RuntimeError):mic.bands('K20/P1 band pass=1 bin=0 1/65535/100/100\n',1)
    def test_service_evidence(self):
        t,_=mic.collect(174,True)
        r=mic.evaluate(t)
        self.assertTrue(r['ios_capture_verified'] and r['two_tone_response_verified'])
        self.assertFalse(r['video_recording_checked'] or r['user_speech_checked'])
        for x,y in [('session=1 filled=336000','session=1 filled=330000'),('P1input: open session=2','lost'),
            ('taken=333824','taken=330000'),('msg=33 txn=5','msg=33 txn=2'),('release=0 irq=4','release=1 irq=4'),
            ('op=3 tid=171 reply=1','op=3 tid=171 reply=0'),('remove=3 restored=1','remove=3 restored=0'),
            ('layout=1 fault=0','layout=1 fault=1'),('pass=1 bin=5 ','pass=1 bin=3 ')]:
            self.assertIn(x,t)
            with self.assertRaises(RuntimeError):mic.evaluate(t.replace(x,y,1))
    def test_parallel_startup(self):
        t,_=mic.collect(176,True)
        r=mic.evaluate(t)
        self.assertTrue(r['two_tone_response_verified'])
        profile=mic.startup(t,r['hardware'])
        self.assertTrue(profile['before_restore_all_vary'] and profile['no_full_scale'])
        self.assertEqual(profile['first_hal_ms'],[210,190])
        self.assertEqual([v['periods'] for v in profile['sessions']],[10,10])
        for row in profile['sessions']:
            self.assertLess(row['first'],row['due'])
            self.assertLessEqual(row['due'],row['done'])
        for a,b in [('due=385790','due=185790'),('nonzero=7942','nonzero=9601'),
                    ('varying=10','varying=11'),('P1hpf: session=1','P1lost: session=1')]:
            self.assertIn(a,t)
            with self.assertRaises(RuntimeError):mic.startup(t.replace(a,b,1),r['hardware'])
        # Missing 100-ms values must never be inferred from neighbours.
        for v in [' 1026/367106/8049/11780',' 1311/372710/22455/15909']:
            self.assertIn(v,t)
            with self.assertRaises(RuntimeError):mic.evaluate(t.replace(v,'',1))
