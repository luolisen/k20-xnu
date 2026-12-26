import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import wifi_power_pair as p

class Pair(unittest.TestCase):
    def test_strict_pair(self):
        a=dict(kernel=b'k',ramdisk=b'r',p1map=b'm',cmdline=b'p1rtc=0 p1_join=1 ufs_write=0 modem=0 ipa_preboot=2 wifi_file=0 p1_rmtfs=1')
        b=dict(a,cmdline=a['cmdline'].replace(b'rtc=0',b'rtc=1')+b' wifi_tx_auto=1')
        self.assertEqual(len(p.same(a,b)),64)
        for bad in (a,dict(b,kernel=b'x'),dict(b,ramdisk=b'z'),dict(b,p1map=b'X'),
                    *(dict(b,cmdline=b['cmdline']+v) for v in (b' wifi_tx_auto=1',b' x=1',b' p1_join=0',b'!')),
                    dict(b,cmdline=b['cmdline'].replace(b'ufs_write=0',b'ufs_write=1'))):
            with self.assertRaises(RuntimeError):p.same(a,bad)
