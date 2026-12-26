import os,sys,unittest,socket,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import wifi_join as w,ram

class TestJoin(unittest.TestCase):
    def test_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            args=ram.ios_args(0,7,d/'root-audio.apfs','panel',False,9,5,3,False,True,3,0,True,2)+' p1_join=1'
            self.assertEqual(ram.wifi_width_args(args,d),args)
            (d/'wifi-20').write_text('20\n')
            with self.assertRaises(RuntimeError):ram.wifi_width_args(args,d)
            for name in ('ram-join','from-store.json'):(d/name).touch()
            self.assertEqual(ram.wifi_width_args(args,d),args+' wifi_wide=0')
            for bad in [args.replace('modem=0','modem=1'),args.replace('ufs_write=0','ufs_write=1'),
                        args+' wifi_wide=1',args+' p1_bus=1',args+' var_hfs=disk',args+' loader_return_after=120']:
                with self.assertRaises(RuntimeError):ram.wifi_width_args(bad,d)
            (d/'wifi-20').write_text('40\n')
            with self.assertRaises(RuntimeError):ram.wifi_width_args(args,d)
    def test_wire(self):
        for a,b in ((1,8),(32,63),(30,8),(1,63)):
            self.assertTrue(w.valid(w.packet('a'*a,'z'*b)))
        for a,b in ((0,8),(33,8),(5,7),(5,64)):
            with self.assertRaises(RuntimeError):w.packet('x'*a,'y'*b)
        for p in (b'',b'0108' + b'a'*8,b'xx08'+b'z'*9,b'0108'+b'z'*8+b'\0',
                  b'0108'+b'y'*10,b'ff09'+b'1'*9):
            self.assertFalse(w.valid(p))

    def test_consumer(self):
        with tempfile.TemporaryDirectory() as q:
            exe=Path(q)/'check'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-I',P1/'src',P1/'tests/join.c','-o',exe],check=True)
            subprocess.run([exe],check=True)

    def test_mode(self):
        with tempfile.TemporaryDirectory() as q:
            d=Path(q)
            for t in ['audio-probe','from-store.json','interactive','ios.xnup']:(d/t).touch()
            self.assertFalse(w.target(d));self.assertTrue(ram.user_screen_target(d))
            (d/'ram-join').touch()
            self.assertTrue(w.target(d));self.assertTrue(ram.user_screen_target(d))
            (d/'request-screen').touch()
            self.assertTrue(w.target(d));self.assertTrue(ram.user_screen_target(d))
            for tag in ['request-stop','installed-package','use-var','lab.map','results.json','candidate.json',
                        'interactive-returned']:
                (d/tag).touch()
                self.assertFalse(w.target(d))
                self.assertFalse(ram.user_screen_target(d))
                (d/tag).unlink()

    def test_monitor(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root).resolve()
            d=p/'runs/20261220T000000Z'
            d.mkdir(parents=True)
            with patch.object(w,'PRIVATE',p),patch.object(w,'verify') as verify,patch.object(w.subprocess,'run') as usb:
                usb.return_value.returncode=0
                m=w.Monitor(d)
                try:
                    self.assertIsNone(m.poll())
                    self.assertEqual(m.path.stat().st_mode&0o777,0o600)
                    for body,rc in [(b'incorrect',6),(w.packet('sample','test-sample'),0)]:
                        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as c:
                            c.connect(str(m.path));c.sendall(body);c.shutdown(socket.SHUT_WR)
                            self.assertEqual(m.poll(),rc)
                            self.assertEqual(c.recv(1),bytes([rc]))
                    usb.assert_called_once()
                    self.assertEqual(usb.call_args.args[0],[w.TOOL])
                    self.assertEqual(verify.call_count,2)
                finally:m.close()
                self.assertFalse(m.path.exists())

    def test_only_fresh_manual_capture(self):
        with tempfile.TemporaryDirectory() as q:
            d=Path(q)
            for t in ['audio-probe','from-store.json','request-screen','ram-join']:(d/t).touch()
            with patch.object(ram,'log'),patch.object(ram,'screenshot') as shot:
                os.utime(d/'request-screen',(1,1))
                ram.user_screen('x',d);shot.assert_not_called()
                (d/'request-screen').touch()
                ram.user_screen('x',d);shot.assert_called_once()
                ram.user_screen('x',d);shot.assert_called_once()
                (d/'ram-join').unlink()
                (d/'request-screen').touch()
                ram.user_screen('x',d);self.assertEqual(shot.call_count,2)
