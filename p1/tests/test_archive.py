"""Offline archive, synthetic buffers only. Never contacts ADB."""
import os,sys,subprocess,struct,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import recovery_archive as arc
import runpy,random
check_map=runpy.run_path(str(P1/'scripts/audit-archive.py'))['check_map']
class Archive(unittest.TestCase):
    size=64<<20
    text='# Domain logfile created by partclone.f2fs v0.3.44\n0x04000000 ?\n0x0 0x200000 +\n0x200000 0x100000 ?\n0x300000 0x1000 +\n0x301000 0x3cff000 ?\n'
    def test_map(self):
        spans=arc.domain(self.text,self.size,self.size,1<<20)
        self.assertEqual(spans,[(0,2<<20),(3<<20,4096),(48<<20,16<<20)])
        blob=arc.plan(self.size,spans)
        self.assertEqual(arc.decode_plan(blob),(self.size,spans))
        for old,new in [('0x04000000','0x05000000'),('0x301000','0x302000'),('0x200000 0x100000','0x1ff000 0x100000'),
                        ('0x1000 +','0x1001 +'),('0x3cff000 ?','0x3cff000 -'),('0x200000 +','0x200000 ?')]:
            with self.subTest(new=new),self.assertRaises(RuntimeError):
                arc.domain(self.text.replace(old,new),self.size,self.size,1<<20)
        for bad in (blob[:-1],b'X'+blob[1:],blob+b'x',blob[:24]+blob[40:]+blob[24:40]):
            with self.assertRaises(RuntimeError):arc.decode_plan(bad)
    def test_both_superblocks(self):
        h=bytearray(3072);h[:4]=bytes.fromhex('1020f5f2')
        for k,fmt,n in [(16,'I',12),(36,'Q',self.size//4096),(92,'I',512)]:struct.pack_into('<'+fmt,h,k,n)
        g=bytes(1024)+h
        self.assertEqual(arc.geometry(g+g,self.size),(self.size,2<<20))
        with self.assertRaises(RuntimeError):arc.geometry(g+g[:-1]+b'x',self.size)
        with self.assertRaises(RuntimeError):arc.geometry(g+g,self.size-4096)
    def test_live_coverage(self):
        unit=4096; main=1024*unit
        for bit in range(32):
            mask=(1<<(31-bit)).to_bytes(4,'big')
            where=main+bit*unit
            self.assertEqual(check_map(mask,[(0,main),(where,unit),(main+32*unit,unit)],main),0)
            with self.assertRaisesRegex(RuntimeError,'1 allocated'):
                check_map(mask,[(0,where),(where+unit,32*unit)],main)
        self.assertEqual(check_map(b'\xff'*4,[(0,main+unit),(main+unit,30*unit),(main+31*unit,5*unit)],main),0)
        with self.assertRaisesRegex(RuntimeError,'32 allocated'):
            check_map(b'\xff'*4,[(0,main),(main+32*unit,unit)],main)
        rng=random.Random(42)
        for _ in range(250):
            m=rng.randbytes(8)
            spans=[];hit=set()
            for _ in range(5):
                k=rng.randrange(-10,70);n=rng.randrange(1,34)
                hit.update(range(k,k+n));spans.append((main+k*unit,n*unit))
            missing=sum(bool(m[i//8] & (128>>(i%8))) for i in range(64) if i not in hit)
            if missing:
                with self.assertRaisesRegex(RuntimeError,'^%d allocated'%missing):check_map(m,spans,main)
            else:self.assertEqual(check_map(m,spans,main),0)
    def test_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);reader=root/'reader';raw=root/'input';plan=root/'plan'
            subprocess.run(['cc','-DP1_FILE_TEST','-Wall','-Wextra','-Werror','-O2','-fsanitize=address,undefined',
                            P1/'src/backup-reader.c','-o',reader],check=True)
            spans=arc.domain(self.text,self.size,self.size,1<<20)
            h=arc.plan(self.size,spans)
            with raw.open('wb') as f:
                f.truncate(self.size);f.seek(3<<20);f.write(b'x'*4096)
                f.seek(self.size-4096);f.write(b'z'*4096)
            plan.write_bytes(h)
            got=subprocess.check_output([reader,plan,raw])
            self.assertEqual(len(got),sum(n for _,n in spans))
            self.assertEqual(got[2<<20:(2<<20)+4096],b'x'*4096)
            self.assertTrue(got.endswith(b'z'*4096))
            for bad in (h[:-1],h[:24]+struct.pack('<QQ',0,self.size+4096)+h[40:],h[:40]+struct.pack('<QQ',4096,4096)+h[56:]):
                plan.write_bytes(bad);r=subprocess.run([reader,plan,raw],capture_output=True)
                self.assertNotEqual(r.returncode,0);self.assertFalse(r.stdout)
if __name__=='__main__':unittest.main()
