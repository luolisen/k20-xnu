"""Use the current driver and real local tuning table with synthetic data."""
import platform,sys,subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_tuning as tuning
import camera_vector as v

class VectorMarker(unittest.TestCase):
    def test_startup(self):
        a='raphael-camera: session=2 start=1, test\n'
        b=v.FIRST+'\nraphael-camera: session=2 end ok=1 stopped=1 cleanup=1 test\n'
        m=v.READY+'\n'
        self.assertTrue(v.verify_marker(a+m+b,2,True))
        self.assertFalse(v.verify_marker(a+b,2,False))
        for raw in [a+b,a+m+m+b,m+a+b,a+b+m,a+m.replace('ready=1','ready=0')+b,
                    a+m.replace('1504','1502')+b,a+m.replace('ready=1','ready=10')+b]:
            with self.assertRaises(RuntimeError):v.verify_marker(raw,2,True)
        with self.assertRaises(RuntimeError):v.verify_marker(a+m+b,2,False)
        with self.assertRaises(RuntimeError):v.verify_marker(a+m+b,3,True)

@unittest.skipUnless(platform.machine()=='arm64','native ARM64 SIMD required')
class PreviewVector(unittest.TestCase):
    def test_neon(self):
        self.check_frames([],10368)
    def test_video(self):
        self.check_frames(['-DP1_VIDEO_NEON=1'],9984)
    def test_front_preview(self):
        self.check_frames([],10368,True)
    def test_front_video(self):
        self.check_frames(['-DP1_VIDEO_NEON=1'],9984,True)
    def check_frames(self,extra,expected,front=False):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);exe=d/'vector';table=d/'table'
            table.write_bytes(tuning.build(front=front)[0])
            if front:extra=extra+['-DP1_TEST_FRONT=1']
            subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror',
                '-DP1_PREVIEW_NEON=1',*extra,'-fsanitize=address,undefined','-fno-sanitize-recover=all',
                '-I',tuning.S/'userland/src',P1/'tests/camera_vector.c','-o',exe],check=True)
            out=subprocess.check_output([exe,table,'0'],text=True)
            self.assertIn(f'exact=128 accelerated={128 if front else 112} full=16 row_pairs={expected} ',out)
