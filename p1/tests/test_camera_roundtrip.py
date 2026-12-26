"""Real on-device file/index/decode evidence and contradictory log mutations."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_roundtrip as rt
class RoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b,=rt.trap.read('20261220T135643Z')
        cls.text=b.decode(errors='replace').replace('\r','')
    def test_real_rear(self):
        r=rt.inspect(self.text)
        self.assertTrue(r['automated_recording_verified'])
        self.assertEqual((r['video_sensors'],r['track_samples'],r['video']['mean_fps']),(['rear'],200,15.049))
        self.assertFalse(r['audio_content_verified'])
        self.assertEqual([x['code'] for x in r['format_errors']],[-12900,-12900])
    def test_missing_frames_and_changes(self):
        for a,b in [('bad=0 complete=1','bad=1 complete=1'),('expected=69','expected=70'),
             ('span_us=4518333','span_us=4818333'),('stable=1 error=0','stable=0 error=0'),
             ('closed frames=69','closed frames=68'),('payload=69','payload=68'),
             ('P1decode: frames=','P1decode: unverified\nP1decode: frames='),
             ('P1race: well','P1ui: missing'),('P1avc: registered','p1ui-owner: physical input\nP1avc: registered')]:
            with self.subTest(token=a):
                bad=self.text.replace(a,b)
                self.assertNotEqual(bad,self.text)
                self.assertFalse(rt.inspect(bad)['automated_recording_verified'])
    def test_no_hevc_credit(self):
        b,=rt.trap.read('20261220T133416Z')
        self.assertFalse(rt.inspect(b.decode(errors='replace').replace('\r',''))['video_decode_verified'])
