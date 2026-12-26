import tempfile,subprocess,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
class Inline(unittest.TestCase):
    def test_seed_decoder(self):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'inline'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-Wno-return-type','-Wno-unused-function',
                '-I',P1/'src','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                P1/'tests/loader-inline.c','-lz','-o',exe],check=True)
            subprocess.run([exe],check=True)
