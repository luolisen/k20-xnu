from pathlib import Path
import subprocess,sys,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_tuning as tuning

class Meter(unittest.TestCase):
    def test_front_raw10(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);exe=d/'meter';table=d/'table'
            table.write_bytes(tuning.build(front=True)[0])
            subprocess.run(['clang','-std=c11','-O2','-Wall','-Wextra','-Werror',
                '-DP1_PREVIEW_NEON=1','-DP1_VIDEO_NEON=1','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                '-I',tuning.S/'userland/src',P1/'tests/camera_front_meter.c','-o',exe],check=True)
            self.assertIn('rear isolation passed',subprocess.check_output([exe,table],text=True))
