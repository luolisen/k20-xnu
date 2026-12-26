import subprocess,tempfile,unittest
from pathlib import Path

class Hall(unittest.TestCase):
    def test_transaction(self):
        src=Path(__file__).with_name('hall.c')
        with tempfile.TemporaryDirectory() as work:
            binary=Path(work)/'hall'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',src,'-o',binary],check=True)
            subprocess.run([binary],check=True)
