"""Replay the native pulse timing and show why USB and unrelated events do not count."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from gnss_device import native_haptics
class NativeHaptics(unittest.TestCase):
    def setUp(self):
        a='P1act: pulse=2 peak=28490 frames=34816 elapsed_us=60232 status=0 fault=0'
        b='P1act: pulse=3 peak=28490 frames=106752 elapsed_us=61223 status=0 fault=0'
        self.text='\n'.join(['P1act: ready=1 wf=0 min_gap_ms=150',
            'P1act: pulse=1 peak=906 frames=6400 elapsed_us=60738 status=0 fault=0',
            'P1core: capable=1 created=1 running=1 error=0','P1core: pattern=1 player=1 started=1 error=0',
            a,b,'P1core: stop=1 events=2'])
        self.ring='\n--- kernel message buffer ---\n[  125.593478]: '+a+'\n[  127.086807]: '+b
    def test_native(self):
        r=native_haptics(self.text,self.ring,3,0,175104)
        self.assertEqual((r['pattern_pulse_numbers'],r['pattern_interval_us']),([2,3],1493329))
        self.assertTrue(r['pattern_matched'])
        self.assertFalse(r['physical_feel_verified'])
    def test_mismatch(self):
        for s,log in [(self.text,self.ring.replace('127.','128.')),(self.text,''),
                      (self.text.replace('player=1','player=0'),self.ring),
                      (self.text.replace('P1act: pulse=3','P1buzz: group=1\nP1act: pulse=3'),self.ring)]:
            self.assertFalse(native_haptics(s,log,3,0,175104)['pattern_matched'])
        for s in ['status=8','status=0 fault=1','fault=1']:
            with self.assertRaises(RuntimeError):
                native_haptics(self.text.replace('status=0 fault=0',s),self.ring,3,0,175104)
        with self.assertRaises(RuntimeError):native_haptics(self.text,self.ring,3,1,175104)
        with self.assertRaises(RuntimeError):native_haptics(self.text,self.ring,3,0,60000)
if __name__=='__main__':unittest.main()
