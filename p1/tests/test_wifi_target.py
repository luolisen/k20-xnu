import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import wifi_target

class Target(unittest.TestCase):
    def test_selection(self):
        self.assertEqual(wifi_target.exercise()['cases'],2048)
