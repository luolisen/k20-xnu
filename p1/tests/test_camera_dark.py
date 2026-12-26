import subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_tuning as tuning

def exercise():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);exe=d/'dark';table=d/'table'
        table.write_bytes(tuning.build()[0])
        subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror',
            '-DP1_PREVIEW_NEON=1','-DP1_VIDEO_NEON=1','-fsanitize=address,undefined','-fno-sanitize-recover=all',
            '-I',tuning.S/'userland/src',P1/'tests/camera_dark.c','-o',exe],check=True)
        return subprocess.check_output([exe,table],text=True)
class Dark(unittest.TestCase):
    def test_filter(self):
        self.assertIn('8 paths, 240 repeated exposures and uncover passed',exercise())
if __name__=='__main__':print(exercise())
