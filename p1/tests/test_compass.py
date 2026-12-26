"""Exercise the private Compass workload and the math with no phone attached."""
from pathlib import Path
import contextlib,io,subprocess,tempfile,unittest
from test_motion import P1,emitter,ram,ref

class Compass(unittest.TestCase):
    def test_geometry_and_light_lifecycle(self):
        with tempfile.TemporaryDirectory() as d:
            t=Path(d)
            (t/'motion-vectors.inc').write_text(emitter(True))
            for name,flags,expected in (('bearing',[],'30600 rotations'),
                    ('motion',['-DP1_TEST_FUSION=1','-DP1_TEST_COMPASS=1'],'22 ports, 32 exact requests')):
                obj=t/name
                subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-Ip1/src','-I',t,
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',*flags,
                    P1/'tests'/(name+'.c'),'-o',obj],check=True,cwd=P1.parent)
                self.assertIn(expected,subprocess.check_output([obj],text=True))
    def test_profile(self):
        parser=ram.argument_parser()
        self.assertEqual(parser.parse_args(['ios','--slpi-compass']).slpi_survey,8)
        for arg in ('--slpi-survey','--slpi-motion','--slpi-fusion','--nfc-poll'):
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(['ios','--slpi-compass',arg])
        args=ram.adaptive_args(ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)).split()
        ref.slpi.profile(args+['p1_slpi=8'],8)
        for flag in ('cam=1','modem=1','ufs_write=1','p1_slpi=7','p1_join=1','adsp=1'):
            with self.assertRaises(RuntimeError):ref.slpi.profile(args+['p1_slpi=8',flag],8)
        ref.compass_target()
    def test_requested_display(self):
        with tempfile.TemporaryDirectory() as d:
            t=Path(d)
            (t/'slpi-survey').write_bytes(b'8\n')
            self.assertFalse(ram.user_screen_target(t))
            (t/'from-store.json').touch()
            self.assertTrue(ram.user_screen_target(t))
            for name in ('installed-package','request-stop','account-panel','manual-sign-in','catalog','ram-join',
                         'use-var','results.json','lab.map','interactive-returned'):
                (t/name).touch();self.assertFalse(ram.user_screen_target(t));(t/name).unlink()
            (t/'slpi-survey').write_bytes(b'7\n')
            self.assertFalse(ram.user_screen_target(t))
            (t/'slpi-survey').unlink();(t/'value').write_bytes(b'8\n');(t/'slpi-survey').symlink_to(t/'value')
            self.assertFalse(ram.user_screen_target(t))

    def test_panel_geometry(self):
        from compass_display import compare
        self.assertEqual(compare('15 N',435.36,536.40),41)
        self.assertEqual(compare('0 N',540,522),0)
        self.assertEqual(compare('337 N',688.35654,551.72666),84)
        with self.assertRaises(RuntimeError):compare('337 N',693.9,552.8)
        self.assertEqual(compare('90 E',146,916),0)
        self.assertEqual(compare('270 W',934,916),0)
        for sample in [('0 S',540,522),('0 N',540,916),('360 N',540,522),('15 N',540,522),('15',435,537)]:
            with self.subTest(sample=sample),self.assertRaises(RuntimeError):compare(*sample)

    def test_failed_als_and_live_apple_compass(self):
        from slpi_device import PRIVATE,reads,continuous,parse,slpi
        from compass_failure import trace
        import compass_device
        def rebuild(run):
            d=PRIVATE/'runs'/run
            raw,excluded=continuous(reads(d,d))
            self.assertFalse(excluded)
            return raw.decode('utf8','replace').replace('\r','')
        failed=rebuild('20261220T192455Z')
        self.assertEqual(trace(failed)['same_fault_sites'],18)
        for source in ('P1sensor: done=10 clean=1','closed=22','restore=1 retained=0','exited due to SIGSEGV'):
            with self.subTest(source=source),self.assertRaises(RuntimeError):trace(failed.replace(source,'',1))
        fw,_=slpi.verify()
        with self.assertRaises(RuntimeError):parse(failed,fw,8)
        t=rebuild('20261220T193008Z')
        doc=parse(t,fw,8)
        live=doc['compass']
        self.assertTrue(doc['rpc']['clean'] and doc['clean_link'] and doc['ssc']['clean'])
        self.assertEqual(live['backboardd_spawns'],1)
        self.assertEqual(live['launchd_spawns'],1)
        self.assertEqual(live['last_reads']['heading'],5185)
        self.assertEqual(live['last_delivery']['distinct'],864)
        self.assertEqual(live['last_delivery']['gap'],868)
        self.assertEqual(live['quality_zero']['gyro']['before'],4)
        self.assertEqual(live['quality_zero']['gyro']['after'],0)
        self.assertTrue(live['magnetic_data_read'])
        self.assertFalse(live['light']['service'] or live['absolute_bearing_verified'])
        self.assertEqual(doc['fusion']['valid_heading_callbacks'],0)
        for x,y in (('matched=119','matched=120'),('delta_avg=204','delta_avg=555'),
                    ('P1initial: type=2 before=4','P1initial: type=2 before=3'),
                    ('frames=4 pulls=47','frames=1 pulls=47'),('ready=1 uid=501','ready=1 uid=0'),
                    ('disabled=1 io=0','disabled=2 io=0'),('consumed=100','consumed=95'),
                    ('P1lux: service=0 opened=0','P1lux: service=0 opened=1'),
                    ('signature=1 requested=1','signature=0 requested=1'),
                    ('distinct=864','distinct=5186'),('P1bridge: tick=100','P1bridge: tick=101')):
            self.assertIn(x,t)
            with self.subTest(x=x),self.assertRaises(RuntimeError):compass_device.parse(t.replace(x,y,1),doc)
        fault=' (user/501/UIKitApplication:com.apple.compass[294c][rb-legacy] [211]) <Notice>: exited due to SIGSEGV\n'
        self.assertEqual(compass_device.parse(t+'\n'+fault,doc)['known_fault_records'],1)
        with self.assertRaises(RuntimeError):
            compass_device.parse(t+'\nSuccessfully spawned backboardd[88]\n',doc)
