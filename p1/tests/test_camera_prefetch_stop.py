import subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import S

class CancelPrefetch(unittest.TestCase):
    def test_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'prefetch-stop'
            subprocess.run(['clang','-std=c11','-O2','-pthread','-Wall','-Wextra','-Werror',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',S/'userland/src',
                P1/'tests/camera_prefetch_stop.c','-o',exe],check=True)
            result=subprocess.check_output([exe],text=True,timeout=30)
            self.assertIn('500 cases, 100 first-read cancellations, zero extra reads',result)
