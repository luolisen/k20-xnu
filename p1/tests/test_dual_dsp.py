"""Dual DSP tests are offline. Never start a kernel or touch USB."""
import contextlib,copy,io,subprocess,unittest
from pathlib import Path
from test_slpi import s,ram
import dual_dsp,bootline

class DualDSP(unittest.TestCase):
    def test_board(self):
        dt=s.board.tree()
        doc=dual_dsp.hardware(dt)
        self.assertTrue(doc['exclusive_firmware_regions'])
        self.assertEqual((doc['audio_sid'],doc['sensor_sid']),(6945,1441))
        for node,prop in [('/soc/qcom,lpass@17300000','memory-region'),
                          ('/soc/qcom,smp2p-adsp@1799000c','qcom,ipc'),('/soc/qcom,glink/adsp','mboxes'),
                          ('/soc/qcom,msm-audio-apr/qcom,msm-audio-ion','iommus')]:
            bad=dict(dt);bad[node]=dict(dt[node]);v=bad[node][prop]
            bad[node][prop]=v[:-1]+bytes([v[-1]^1])
            with self.subTest(prop=prop),self.assertRaises(RuntimeError):dual_dsp.hardware(bad)
    def test_isolation(self):
        parser=ram.argument_parser()
        self.assertEqual(parser.parse_args(['ios','--slpi-audio']).slpi_survey,9)
        for other in ('--slpi-fusion','--slpi-compass','--slpi-survey','--nfc-poll'):
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(['ios','--slpi-audio',other])
        a=ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)
        a=ram.adaptive_args(a).replace(' adsp=0 ',' adsp=1 ')+' p1_slpi=9 sound=4 sound_below=240 sound_gain=0'
        self.assertGreaterEqual(bootline.require(a)['remaining'],0)
        args=a.split();s.profile(args,9)
        with self.assertRaises(RuntimeError):s.profile(args,8)
        for k in ('adsp=1','sound=4','sound_below=240','sound_gain=0','p1_slpi=9','ufs_write=0','modem=0'):
            with self.subTest(k=k),self.assertRaises(RuntimeError):s.profile([x for x in args if x!=k],9)
        for k in ('mic=1','p1_join=1','sound_guard_as=0','sound=4','cam=1','ufs_write=1','p1_slpi=8','adsp_step=7'):
            with self.subTest(k=k),self.assertRaises(RuntimeError):s.profile(args+[k],9)
    def test_dual_edge_evidence(self):
        import dual_dsp_device as v
        text=('P1pair: attached=1 audio_slot=7 audio_cb=5\n'
              'P1pair: memory=1 audio_bytes=196608 sensor_bytes=196608\n'
              'P1pair: mapped=1 sensor_slot=8 sensor_cb=6 audio_live=1\n'
              'P1pair: restored=1 audio_live=1\n')
        a,m,sensor,release=v.events(text)
        self.assertEqual((a['audio_cb'],sensor['sensor_cb'],release['audio_live']),(5,6,1))
        for prior,after in (('sensor_slot=8','sensor_slot=7'),('sensor_cb=6','sensor_cb=5'),
                ('audio_live=1','audio_live=0'),('sensor_bytes=196608','sensor_bytes=0'),
                ('restored=1','restored=0'),('audio_cb=5','audio_cb=256'),
                ('P1pair: mapped','P1pair: partial'),('memory=1','memory=-1')):
            with self.subTest(prior=prior),self.assertRaises(RuntimeError):v.events(text.replace(prior,after))
        with self.assertRaises(RuntimeError):v.events(text+text)
        with self.assertRaises(RuntimeError):v.events('\n'.join(text.splitlines()[1:]))
    def test_status_reassembly_requires_both_reads(self):
        import dual_dsp_device as v
        line='P1hid: tick=300 type=2 service=1 opened=1 us=-1 sets=2 copies=0 seen=3 sent=3 nonzero=3 corrected=3 over=0 stale=0 errors=0'
        inner='P1cal: type=8 events=3 quality=2 flags=1 applied=3'
        for pos in range(12,len(line)):
            source=line[:pos]+inner+'\n'+line[pos:]+'\n'
            original='\n'+source
            real,proof=v.separate(source,original)
            self.assertEqual(real,inner+'\n'+line+'\n')
            self.assertEqual(proof[0]['offset'],pos)
            for wrong in ('',original+original,original[:-3]+'4\n'):
                with self.assertRaises(RuntimeError):v.separate(source,wrong)
        for corrupt in (source.replace('type=8','type=X'),source.replace('stale=0','stale=?')):
            with self.assertRaises(RuntimeError):v.separate(corrupt,'\n'+corrupt)
    def test_concurrent_shutdown_status(self):
        import dual_dsp_device as v
        user='P1hid: tick=44801 type=2 service=1 opened=1 us=0 sets=15 copies=0 seen=26980 sent=2183 nonzero=2183 corrected=2183 over=0 stale=0 errors=0'
        done='P1hid: done=44801 failures=0 mask=7'
        stream='P1ssc: stream=4 configs=0 samples=11 changes=10 first=991667666 last=4605299713 disable=1 reply=1 result=0 error=0'
        limits='P1ssc: range=4 min=-2/0/0 max=5657/0/0'
        quality='P1quality: type=4 unavailable=0 low=0 medium=0 high=11 missing=0 factory=0 published=11 batched=0'
        slot='P1ssc: slot=13 type=5 sent=1 reply=1 client=1 result=0 error=0 packets=1 bad=0 foreign=0 late=0 other=0 close=1'
        for inner in (stream,limits,quality,slot):
            if inner==slot:
                raw=slot[:6]+done+'\n'+slot[6:]+'\n';want=[done,slot]
            elif inner==quality:
                raw=inner[:20]+user[:78]+inner[20:]+'\n'+user[78:]+'\n';want=[inner,user]
            else:
                raw=user[:80]+inner+'\n'+user[80:]+'\n';want=[inner,user]
            prefix='\n'+raw+'\n--- kernel message buffer ---\n'
            witness='[  587.353229]: '+inner+'\n'
            verified,proof=v.separate(raw,prefix+witness)
            self.assertEqual(verified.splitlines(),want)
            self.assertEqual(len(proof),1)
            for bad in (prefix,prefix+2*witness,prefix+witness[:-2]+'6\n',prefix.replace(raw,'')+witness):
                with self.subTest(tag=inner[:15]),self.assertRaises(RuntimeError):v.separate(raw,bad)
        for bad in (stream.replace('4605299713',str(2**64)),limits.replace('-2',str(-2**32))):
            raw=user[:80]+bad+'\n'+user[80:]+'\n'
            with self.assertRaises(RuntimeError):
                v.separate(raw,'\n'+raw+'\n--- kernel message buffer ---\n[  1.0]: '+bad+'\n')
    def test_live_drain(self):
        from test_motion import P1,emitter
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            t=Path(d)
            (t/'motion-vectors.inc').write_text(emitter(True))
            for flags,result in [([],'22 ports, 32 exact requests'),
                    (['-DP1_TEST_MISSING_STOP=1'],'expired reply recorded, 22 clients closed')]:
                cmd=['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-I',P1/'src','-I',t,
                    '-DP1_TEST_FUSION=1','-DP1_TEST_COMPASS=1','-DP1_TEST_CONTINUOUS=1',
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',*flags,
                    P1/'tests/motion.c','-o',t/'test']
                subprocess.run(cmd,check=True)
                self.assertIn(result,subprocess.check_output([t/'test'],text=True))
