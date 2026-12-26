"""Exact release and RAM command lines, runtime gates, and real assembled inputs."""
import json,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_package as pkg,store_candidate as trial,store_camera as cam
from store_root import U
from pack_ram import S
from ios_images import verified

OPTS=dict(rear_warmup=4,handset_av=True)

class StoreAV(unittest.TestCase):
    def test_options(self):
        self.assertEqual(pkg.camera_options({}),{})
        self.assertEqual(pkg.camera_options({'rear_warmup':4}),{'rear_warmup':4})
        self.assertEqual(pkg.camera_options(OPTS),OPTS)
        for row in ({'handset_av':True},{'rear_warmup':8},{'rear_warmup':True},
                    {'rear_warmup':4,'handset_av':1},{'rear_warmup':4,'handset_av':False}):
            with self.subTest(row=row),self.assertRaises(RuntimeError):pkg.camera_options(row)
        for flag in (None,0,'1',1):
            with self.subTest(flag=flag),self.assertRaises(RuntimeError):pkg.camera_request(4,flag)
    def test_original_production(self):
        for run in ('20261220T025420Z','20261220T060914Z'):
            base,meta=pkg.verify(run,False)
            line=(base/'args.txt').read_text().strip()
            self.assertEqual(pkg.bootargs(base/'root-store.apfs',**pkg.camera_options(meta)),line)
            self.assertNotIn('p1_av=',line)
            self.assertIn('wifi_loud=1',line)
    def test_release_boundaries(self):
        root=Path('root-store.apfs')
        disk=pkg.bootargs(root,**OPTS)
        ram=trial.args_for(root,**OPTS)
        self.assertLessEqual(len(ram.encode('ascii')),525)
        self.assertEqual(ram,disk.replace('p1_md=0 p1_bus=3','p1_md=1 p1_gen=0 p1_bus=2 p1_inline=1'))
        trial.profile(ram,root,**OPTS)
        for line in (disk,ram):
            self.assertNotIn('wifi_loud',line)
            for word in ('p1_av=2','p1_slim=10','wifi_file=0','modem=0','cam_warmup=4','ufs_write=0'):
                self.assertEqual(line.split().count(word),1)
        for bad in (disk,ram+' p1_cycle=1',ram.replace('p1_av=2','p1_av=1'),ram.replace('ufs_write=0','ufs_write=1')):
            with self.assertRaises(RuntimeError):trial.profile(bad,root,**OPTS)
        with self.assertRaises(RuntimeError):pkg.bootargs(root,handset_av=True)
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'profile.c';exe=src.with_suffix('')
            src.write_text('#include "store-av-profile.h"\nint main(int n,char **v){if(n!=2)return 3;'
                'return p1_store_av_args(v[1])?0:1;}\n')
            subprocess.run(['cc','-I',P1/'src','-Wall','-Wextra','-Werror','-Wno-unused-function','-O1',
                            '-fsanitize=address,undefined','-fno-sanitize-recover=all',src,'-o',exe],check=True)
            def test(line,ok):
                self.assertEqual(subprocess.run([exe,line]).returncode,0 if ok else 1)
            test('',False)
            for line in (disk,ram):
                test(line,True)
                for k in ('p1_av=2','p1_slim=10','var_hfs=ufs_darwin_data','cam_warmup=4','modem=0',
                          'cam_af=3','sound=4','cam_session=1','ufs_write=0','p1_rmtfs=1','sound_gain=0'):
                    with self.subTest(param=k):
                        test(line.replace(k,''),False)
                        test(line+' '+k,False)
                        test(line.replace(k,k+'0'),False)
                for k in ('cam_front_motor=0','p1_camdiag=1','p1_join=1','p1_cycle=1','touch_lat=0','touch_exit=1',
                          'loader_return_after=1','ufs_native=0','p1_hobs=1','p1_nfc=1','mic=3','rec_secs=10','p1_ui_guard=2'):
                    with self.subTest(extra=k):test(line+' '+k,False)
            for k in ('p1_inline=1','p1_gen=0'):
                test(disk+' '+k,False)
                test(ram.replace(k,''),False)
            for line in (disk.replace('p1_md=0','p1_md=1'),ram.replace('p1_bus=2','p1_bus=3'),ram+' p1_md=1'):
                test(line,False)
    def test_registration(self):
        log=('P1media: rear and handset profile=1\nP1input: device=1 rate=48000 channels=1 adc=3\n'
             'P1avc: registered status=0\n')
        info=cam.av_runtime(log*3)
        self.assertTrue(cam.av_ready(info))
        self.assertFalse(info['recording_verified_by_startup'])
        for line in log.splitlines():
            self.assertFalse(cam.av_ready(cam.av_runtime(log.replace(line,''))))
        for fault in ('P1input: worker unavailable','P1media: rear and handset profile=0',
                      'P1avc: registered status=-1','P1input: returned session=1 reusable=0',
                      'P1input: open session=1','P1writer: busy=0','P1aclock: refused value',
                      'raphael-camera: session=2 end ok=0','mediaserverd[123] exited due to SIGTRAP'):
            with self.subTest(fault=fault):
                self.assertFalse(cam.av_ready(cam.av_runtime(log+fault)))
        session=('P1input: open session=1\nP1input: close session=1 filled=1 taken=1 late=0 short=0 empty=1\n'
                 'P1input: returned session=1 reusable=1\n')
        self.assertTrue(cam.av_ready(cam.av_runtime(log+session*3)))
    def test_real_outputs(self):
        tree=U/'root-store'
        if not (tree/cam.DEFAULTS).is_file():self.skipTest('requires assembled AV candidate')
        inputs=cam.validate(tree)
        cam.verify_av_inputs(inputs,S/'build/artifacts/kernel.macho')
        for k in (cam.DEFAULTS,cam.MEDIA,cam.AUDIO):
            with self.subTest(file=k),self.assertRaises(RuntimeError):
                cam.verify_av_inputs({**inputs,k:'0'*64},S/'build/artifacts/kernel.macho')
    def test_exact_shutdown_attribution(self):
        h='com.apple.xpc.launchd|2026-12-20 16:50:48.436584 '
        m=h+'(user/501/com.apple.mediaserverd [42]) <Notice>: '
        shutdown=h+'(system) <Error>: System shutdown initiated by kernel - launchd got a SIGTERM\n'
        sig=m+'service state: SIGKILLed\n'
        line=m+'exited due to SIGKILL | sent by launchd.ios[1] during system shutdown\n'
        tail=('loader: persistent stop requests orderly XNU shutdown (sync/unmount enabled)\n'
              'kernel returned: log at test\nP1 lab: returned HFSX bytes=1\n== END OF LOG ==\n')
        original=shutdown+sig+line+tail
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def sample(log):
                (folder/'kernel.log').write_text(log)
                return cam.av_trial_runtime(folder)
            a=sample(original)
            self.assertTrue(a['launchd_shutdown_termination'])
            self.assertFalse(a['media_fault'])
            for alt in (line+original,original+line,original.replace('SIGKILL |','SIGTRAP |'),
                    original.replace('launchd.ios[1]','other[1]'),original.replace('SIGTERM','SIGUSR1'),
                    original.replace('[42]','[41]',1),original.replace('during system shutdown',''),
                    original.replace('== END OF LOG ==',''),sig+line+shutdown+tail,
                    original+'panic(cpu',original.replace('returned HFSX','skipped HFSX')):
                self.assertTrue(sample(alt)['media_fault'])
            (folder/'live-0008.log').write_text(line)
            self.assertTrue(sample(original)['media_fault'])

    def test_same_pid_shutdown_chain(self):
        h='com.apple.xpc.launchd|2026-12-21 18:27:26.677280 '
        m=h+'(user/501/com.apple.mediaserverd [39]) <Notice>: '
        items=['signaled service: Killed: 9','service state: SIGKILLed',
               'scheduling cleanup in 3 sec after sending Killed: 9','exited due to SIGKILL during system shutdown',
               'service state: exited','internal event: EXITED, code = 0']
        header=h+'(system) <Error>: System shutdown initiated by kernel - launchd got a SIGTERM\n'
        body=''.join(m+s+'\n' for s in items)
        ending=('loader: persistent stop requests orderly XNU shutdown (sync/unmount enabled)\n'
                'kernel returned: log at sample\nP1 store: clean shutdown and activation readback=1\n'
                'P1 auto: embedded kernel and root, read-only local system\n'
                'P1 store: dedicated HFSX mailbox\n== END OF LOG ==\n')
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def assess(text):
                (folder/'kernel.log').write_text(header+text+ending)
                return cam.av_trial_runtime(folder,installed=True)
            self.assertTrue(assess(body)['launchd_shutdown_termination'])
            self.assertFalse(assess(body)['media_fault'])
            for s in items:
                for alt in (body.replace(m+s,m.replace('[39]','[38]')+s),body+m+s+'\n'):
                    with self.subTest(msg=s):self.assertTrue(assess(alt)['media_fault'])
            self.assertTrue(assess(body.replace('SIGKILL during','SIGSEGV during'))['media_fault'])
