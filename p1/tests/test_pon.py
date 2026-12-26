import subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
class PON(unittest.TestCase):
    def test_only_soft_reboot_reason(self):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'test-pon'
            subprocess.run(['cc','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',P1/'src',P1/'tests/loader-pon.c','-o',exe],check=True)
            subprocess.run([exe],timeout=30,check=True)
