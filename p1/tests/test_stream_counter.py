import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from stream_device import audio_counters

class Counter(unittest.TestCase):
    def test_interrupt(self):
        prefix='com.apple.xpc.launchd|2026-12-20 09:34:55.635879 (pid/129 [PosterBoard]) <Notice>: Service stub crea'
        row='sound: raphael media ios=0 fed=0 peak=0 back=2002 errors=0 underflows=0 on=0 fault=0\n'
        suffix='ted for com.apple.example\n'
        self.assertEqual(audio_counters(row+prefix+row+suffix),([(0,0,0,2002,0,0,0,0)]*2,1))
        for bad in [prefix+row,prefix+row+suffix[:-1],'noise'+row+suffix,prefix+row+row+suffix,
                    prefix+row.replace('peak','pe ak')+suffix,prefix+row+suffix.replace('ted','ta'),
                    prefix+row.rstrip()+row+suffix,prefix+row.replace('fault=0','fault=00')+suffix]:
            with self.assertRaises(RuntimeError):audio_counters(bad)
