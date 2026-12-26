import io,sys,subprocess,tempfile,unittest,struct
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_layout as geo
import shadow_volume as sh
class Store(unittest.TestCase):
    def test_layout(self):
        l=geo.Layout(503224184832)
        self.assertEqual(l.data_length,494616444928)
        self.assertEqual(l.sectors,120755968)
        for size in (True,1,2**64,2**34,0,-1):
            with self.assertRaises(RuntimeError):geo.Layout(size)
        for index,n in ((-1,4096),(2,4096),(True,4096),(0,1),(1,0),(0,4<<30)):
            with self.assertRaises(RuntimeError):l.system(index,n)
        self.assertEqual(l.system(0,4096),(8<<20,4096))
        self.assertEqual(l.system(1,4096),((4<<30)+(8<<20),4096))
    def test_index(self):
        def sample(rows):
            raw=sh.HEADER.pack(b'K20SHD01',1,len(rows),9000,0,0)+struct.pack('<%dI'%len(rows),*rows)
            return io.BytesIO(raw.ljust(sh.SKIP,b'\0'))
        self.assertEqual(sh.indices(sample([8999,0,6]),9000),(8999,0,6))
        for rows in ([],[0],[0,9000],[8999,1],[0,8999,9001],[0,8999,0]):
            with self.assertRaises(RuntimeError):sh.indices(sample(rows),9000)
    def test_mailbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'store'
            subprocess.run(['cc','-Wall','-Werror','-Wextra','-Wno-return-type','-O2','-I',P1/'src','-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all',P1/'tests/loader-store.c','-o',exe],check=True)
            subprocess.run([exe],check=True)
