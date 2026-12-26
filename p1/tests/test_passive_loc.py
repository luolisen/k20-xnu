import sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gnss_inputs,passive_loc
class Quiet(unittest.TestCase):
    def test_jobs(self):
        jobs=passive_loc.jobs()
        self.assertEqual(len(jobs.splitlines()),3)
        for name in [b'--ram-auto',b'p1-motion',b'av-playback',b'rwtouch',b'torch',b'camera']:
            self.assertNotIn(name,jobs)
    def test_profile(self):
        base='p1_slpi=10 ufs=2 ufs_write=0 modem=0 p1_rmtfs=1 ipa_preboot=2 wifi=1 p1_gnss=2 p1_meas=1 p1_xtra=1'.split()
        gnss_inputs.profile(base)
        for args in [base[:-1],base[:-2]+base[-1:]]+[base+[x] for x in ('p1_wan=1','haptic=9','torch=1','p1_meas=1','p1_bus=3','p1_xtra=2')]:
            with self.assertRaises(RuntimeError):gnss_inputs.profile(args)
    def test_actions(self):
        text='$ /redwood/bin/hello_dyn K20-P1-GNSS-passive\nP1loc: selected=2 low_power_only=1 nv_ram=1\nP1light: begin=1 cb=1 bks=1 notify=1\n'
        self.assertFalse(passive_loc.observed(text)['scripted_ui'])
        for item in ('P1core:','P1act:','P1cm:','P1launch:','P1light: write=1','$ /redwood/bin/rwtouch','$ /redwood/bin/av-playback'):
            with self.assertRaises(RuntimeError):passive_loc.observed(text+item)
