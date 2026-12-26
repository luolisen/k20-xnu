"""Pure host-side failure cases. No adb, fastboot, or USB device is used."""
import sys,unittest,struct,tempfile,subprocess,zlib
from unittest import mock
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from local_cache import descriptor
import ram

class Console(unittest.TestCase):
    def test_joint_camera_profile(self):
        import tavil_wake as codec
        base=ram.ios_args(None,7,Path('root-audio.apfs'),'panel',0,9,5,3,False,True,3,3,True,2)
        joint=base+' cam_hall=3'
        self.assertTrue(codec.camera_profile(joint.split()))
        self.assertTrue(codec.retracted_profile(joint.split()))
        self.assertTrue(codec.camera_profile(codec.REAR))
        for bad in (base,joint+' cam_front_session=1',joint+' cam_front_motor=0',
                    joint.replace('motor=0','motor=1'),joint.replace('hall=3','hall=6'),
                    joint.replace('probe=2','probe=1'),joint.replace(' cam_af=3','')):
            self.assertFalse(codec.retracted_profile(bad.split()))
            with self.assertRaises(RuntimeError):codec.camera_profile(bad.split())

    def test_retracted_hall_watch(self):
        import tavil_wake as codec
        args=' '.join(codec.RETRACTED)+' p1_join=1 ufs_write=0 p1_rmtfs=1 modem=0 p1_slim=7 adsp=1 sound=4'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            self.assertEqual(ram.hall_watch_args(args,d),args)
            (d/'hall-watch').write_bytes(b'passive\n')
            self.assertEqual(ram.hall_watch_args(args,d),args+' p1_hobs=1')
            for wrong in (args+' p1_hobs=1',args.replace('motor=0','motor=1'),
                          args.replace('hall=3','hall=6'),args.replace('ufs_write=0','ufs_write=1'),
                          args+' var_hfs=md2',args+' p1_bus=1',args.replace('p1_join=1','')):
                with self.assertRaises(RuntimeError):ram.hall_watch_args(wrong,d)
            (d/'hall-watch').write_bytes(b'anything')
            with self.assertRaises(RuntimeError):ram.hall_watch_args(args,d)

    def test_sampled_preview(self):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'preview'
            subprocess.run(['cc','-std=c11','-O1','-fsanitize=address,undefined','-Wall','-Wextra','-Werror',
                            '-I',P1/'src',P1/'tests/loader-preview.c','-o',exe],check=True)
            subprocess.run([exe],check=True)
    def test_screenshot_may_fall_back_only_after_a_flip(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(ram,'var',return_value='1080 2340 4320'):
            d=Path(t);out=d/'screen.png'
            with mock.patch.object(ram,'fb',side_effect=RuntimeError('timeout')) as fb:
                with self.assertRaisesRegex(RuntimeError,'timeout'):ram.screenshot('xnuloader',out)
                self.assertEqual(fb.call_count,1)
            def send(serial,action,arg,timeout):
                if arg=='screenshot':raise RuntimeError('scanout changed during snapshot')
                if action=='get_staged':arg.write_bytes(bytes(270*585*4))
                else:self.assertEqual(arg,'p1-preview')
            with mock.patch.object(ram,'fb',side_effect=send):
                ram.screenshot('xnuloader',out)
                self.assertEqual(struct.unpack_from('>II',out.read_bytes(),16),(270,585))

    def test_host_failure_never_reboots_ongoing_run(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ram,'back') as reboot:
            d=Path(tmp); (d/'interactive').touch();(d/'interactive-start').touch()
            ram.finish_console(d);reboot.assert_not_called();self.assertFalse((d/'interactive').exists())
            (d/'interactive-returned').touch();ram.finish_console(d);reboot.assert_called_once()
    def test_stage_timeout_is_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ram,'back') as reboot, \
             mock.patch.object(ram,'var',return_value='xnuloader'),mock.patch.object(ram,'fb',side_effect=['OK',RuntimeError('timeout')]):
            d=Path(tmp); f=d/'ios.xnup';f.write_bytes(b'payload')
            with self.assertRaisesRegex(RuntimeError,'timeout'):ram.run_payload('xnuloader',f,d,0)
            ram.finish_console(d);reboot.assert_not_called()
    def test_no_implicit_timeout_and_no_shots(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ram,'stage_system'), \
             mock.patch.object(ram,'run_payload',return_value=('returned',b'')) as run, \
             mock.patch.object(ram,'ios_result'),mock.patch('ios_images.make_payload') as make:
            d=Path(tmp)
            ram.ios('xnuloader',d,0,7,(d/'system-radio.apfs',d/'root-combined.apfs'),'panel',bt=9,camera=5,compat=True,af=3,front=3,fast_bt=True)
            args=make.call_args.args[2].split()
            self.assertFalse(any(x.startswith('loader_return_after=') for x in args))
            for flag in ('ufs_write=0','p1_rmtfs=1','cam_front_motor=0','cam_front_probe=2','btbaud=3','cam_af=3'):
                self.assertIn(flag,args)
            self.assertNotIn('cam_front_session=1',args)
            self.assertEqual(run.call_args.args[-1],())
    def test_disconnect_then_attach_requires_matching_run(self):
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(ram,'back') as reboot, \
             mock.patch.object(ram,'devices',return_value=['xnuloader']), \
             mock.patch.object(ram,'var',side_effect=['xnuloader','running']), \
             mock.patch.object(ram,'unpack_xnup',return_value={'cmdline':b'epoch=100 cpus=7\0'}), \
             mock.patch.object(ram,'fetch',return_value=b'epoch=100 cpus=1'),mock.patch.object(ram,'monitor_payload') as monitor:
            d=Path(tmp).resolve();(d/'interactive-start').touch();(d/'ios.xnup').touch()
            with self.assertRaisesRegex(RuntimeError,'does not match'):ram.attach(d)
            reboot.assert_not_called();monitor.assert_not_called()
    def test_non_loader_oem_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'unexpected oem command'):ram.fb('xnuloader','oem','flash')
        with self.assertRaisesRegex(RuntimeError,'invalid operation'):ram.fb('xnuloader','erase')

class Cache(unittest.TestCase):
    geo=(100,1099,b'a'*16,b'b'*16)
    def test_python_bounds(self):
        cases=([],[(0,0,3)],[(0,1,0)],[(0,5,2),(2,6,1)],[(0,999,3)],[(1,1,3)],[(0,1,2)],[(0,1,4)],[(0,1,1),(2,3,2)])
        for spans in cases:
            with self.subTest(spans=spans),self.assertRaises(RuntimeError):descriptor(self.geo,12288,0,spans)
    def test_loader_uses_same_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-I',P1/'src',
                            P1/'tests/loader-cache.c','-lz','-o',d/'cache'],check=True)
            data=bytearray(12288);data[32:36]=b'NXSB';data[5000:5005]=b'hello'
            desc=descriptor(self.geo,len(data),zlib.crc32(data),[(0,25,1),(1,7,2)])
            subprocess.run([d/'cache'],input=desc+data,check=True)
if __name__=='__main__':unittest.main()
