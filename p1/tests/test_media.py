import os,struct,subprocess,sys,tempfile,unittest,zlib
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_slot as slot
from store_layout import Layout,BLK,SLOT

class Media(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        base=Path(cls.tmp.name);cls.exe=base/'media'
        subprocess.run(['cc','-Wall','-Wextra','-Werror','-Wno-return-type','-O2','-I',P1/'src','-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all',P1/'tests/loader-media.c','-lz','-o',cls.exe],check=True)
        cls.layout=Layout(503224184832)
        cls.media=(500,499+cls.layout.size//BLK,b'x'*16,b'y'*16)
        cls.files=[base/k for k in ('system','root','kernel')]
        for i,p in enumerate(cls.files):p.write_bytes(bytes([i+1])*8192)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def material(self,k):
        s=self.files[0]
        m=slot.mapping(self.media,self.layout,k,s.stat().st_size,slot.crc_file(s))
        r=slot.slot_record(self.layout,k,3,b'T'*16,m,*self.files)
        return m,r
    def test_real_composed_driver(self):
        for k in range(2):
            m,r=self.material(k)
            self.assertEqual(slot.activation(self.layout,k),(k*SLOT,2*BLK))
            self.assertEqual(slot.validate_record(r,self.layout,m)['slot'],k)
            subprocess.run([self.exe],input=m+r,check=True)
    def test_guarded_file(self):
        exe=Path(self.tmp.name)/'file'
        subprocess.run(['cc','-Wall','-Wextra','-Werror','-Wno-return-type','-O2','-I',P1/'src','-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all',P1/'tests/loader-file.c','-lz','-o',exe],check=True)
        from local_cache import descriptor
        raw=descriptor(self.media,8192,9,[(0,302000,2)])
        subprocess.run([exe],input=raw,check=True)
    def test_binding(self):
        m,r=self.material(0)
        for i in (0,8,12,16,24,32,40,48,56,64,80,112,144,176,4091,4095):
            bad=bytearray(r);bad[i]^=1
            with self.assertRaises(RuntimeError):slot.validate_record(bad,self.layout,m)
        for i in (0,8,12,24,32,40,48,56,176,4091):
            bad=bytearray(r);bad[i]^=1;struct.pack_into('<I',bad,4092,zlib.crc32(bad[:4092]))
            with self.assertRaises(RuntimeError):slot.validate_record(bad,self.layout,m)
        alt,_=self.material(1)
        with self.assertRaises(RuntimeError):slot.validate_record(r,self.layout,alt)
        for bad in (b'',r[:-1],r+b'\0'):
            with self.assertRaises(RuntimeError):slot.validate_record(bad,self.layout,m)
        for g in (0,True,-2,2**63):
            with self.assertRaises(RuntimeError):slot.slot_record(self.layout,0,g,b'T'*16,m,*self.files)
if __name__=='__main__':unittest.main()
