import unittest,tempfile,subprocess
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
class RTC(unittest.TestCase):
    def test_observer(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'rtc'
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                            '-I',P1/'src',P1/'tests/loader-rtc.c','-o',exe],check=True)
            subprocess.run([exe],check=True,timeout=15)
