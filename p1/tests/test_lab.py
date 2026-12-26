"""Data checkpoint tests. All fixtures are disposable and contain no device data."""
import os,struct,sys,unittest,subprocess,tempfile
from pathlib import Path
from unittest import mock
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import lab_volume as lab
import ram
class Header(unittest.TestCase):
    def setUp(self):
        self.h=bytearray(512)
        struct.pack_into('>4sI',self.h,0,b'HX\0\5',0x80002100)
        struct.pack_into('>II',self.h,40,4096,lab.SIZE//4096)
    def test_loader_bus(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'bus'
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all','-I',P1/'src',P1/'tests/loader-bus.c','-o',out],check=True)
            subprocess.run([out],check=True)
    def test_geometry_flags(self):
        lab.header_ok(self.h,self.h)
        for i in (0,1,2,3,40,41,42,43,44,45,46,47):
            bad=self.h.copy();bad[i]^=1
            with self.assertRaises(RuntimeError):lab.header_ok(bad,self.h)
            with self.assertRaises(RuntimeError):lab.header_ok(self.h,bad)
        for mask in (0x0100,0x2000,0x4000,0x8000):
            bad=self.h.copy();struct.pack_into('>I',bad,4,0x80002100^mask)
            with self.assertRaises(RuntimeError):lab.header_ok(bad,self.h)
        with self.assertRaises(RuntimeError):lab.header_ok(self.h[:62],self.h)
    def test_private_generations(self):
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(lab,'LAB',Path(tmp).resolve()),mock.patch.object(lab,'ensure_private'):
            d=lab.LAB
            with mock.patch.object(lab,'SEED',d/'seed.img'),mock.patch.object(lab,'SIZE',4<<20):
                struct.pack_into('>I',self.h,44,lab.SIZE//4096)
                for g in (0,1):
                    p=lab.path_for(g)
                    with p.open('xb') as f:
                        f.truncate(lab.SIZE);f.seek(1024);f.write(self.h);f.seek(lab.SIZE-1024);f.write(self.h)
                        f.seek(4096);f.write(bytes([g]))
                    os.chmod(p,0o600)
                    lab.record(p,g,lab.digest(lab.path_for(0)) if g else None)
                    self.assertEqual(lab.verify(g),p)
                    with self.assertRaises(FileExistsError):lab.record(p,g,lab.digest(lab.path_for(0)) if g else None)
                with p.open('r+b') as f:f.seek(6000);f.write(b'x')
                with self.assertRaisesRegex(RuntimeError,'changed'):lab.verify(1)
                for g in (-1,'../',100000,True):
                    with self.assertRaises(RuntimeError):lab.path_for(g)
    def test_no_promotion_after_panic_or_failed_probe(self):
        with tempfile.TemporaryDirectory() as temp,mock.patch.object(lab,'collect') as collect:
            d=Path(temp);(d/'lab.json').write_text('{"generation":0}')
            msg=b'Hello from a dynamically linked program!\nthe host asked for the end of the run\n'
            for text in (msg,msg+b'panic(cpu',msg+b'K20/P1 data failure'):
                with self.assertRaises(RuntimeError):ram.ios_result(d,0,'returned',text)
            collect.assert_not_called()
if __name__=='__main__':unittest.main()
