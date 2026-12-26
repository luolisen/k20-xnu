"""Read-only review of a real pre-shutdown capture and malformed variants."""
import re,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from snapshot import PRIVATE
import slpi_device,store_motion_live

class ActiveMotion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=PRIVATE/'runs'/'20261220T215503Z'
        files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
        if not files:raise unittest.SkipTest('requires archived release trial')
        raw,_=slpi_device.continuous(files)
        cls.text=raw[:raw.rfind(b'\n')+1].decode('utf8','replace').replace('\r','')
    def test_real_running_interval(self):
        data=store_motion_live.progress(self.text)
        self.assertEqual(data['last']['tick'],1000)
        self.assertEqual(data['hid_checkpoints'],dict(accel=8,gyro=8,mag=8))
        self.assertEqual([v['sent'] for v in data['hid_last'].values()],[4270,2554,845])
    def test_reject_stopped_recording_or_counter_fault(self):
        t=self.text
        for bad in (t+'\nP1pair: joined=1 active=0 link=0 held=0\n',t+t,
                    t.replace('service=1 opened=1','service=0 opened=1'),
                    t.replace('errors=0','errors=1'),t.replace('tick=7000 type=1','tick=1 type=1'),
                    re.sub(r'(?m)^P1hid: tick=\d+ type=3 .*$', '',t)):
            with self.assertRaises(RuntimeError):store_motion_live.progress(bad)
    def test_excludes_non_store_sessions(self):
        for run in ('20261220T215503Z','20261220T215818Z','../runs'):
            with self.assertRaises(RuntimeError):store_motion_live.live(run)
