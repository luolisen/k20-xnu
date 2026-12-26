from pathlib import Path
import sys,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_audio_clock as clock,camera_drain as drain,camera_trap as trap
class Clock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b,=trap.read('20261220T131436Z')
        cls.before=b.decode(errors='replace').replace('\r','')
    def test_real_overlaps(self):
        timing=drain.sample_rows(self.before)
        self.assertTrue(timing['complete'])
        r=clock.characterize(self.before,timing['samples'])
        self.assertEqual((r['observed_pcm'],r['maximum_samples'],r['negative_pts'],r['signature_hits']),
                         (63,20671759,50,50))
        self.assertFalse(r['clock_enabled'])
        self.assertEqual(r['overlap_samples'],{20670818:40,0:12,20670819:5,20670817:5})
        self.assertIn('P1race: keep finder',self.before)
        self.assertNotIn('P1race: well ',self.before)
    def test_missing_records_do_not_join(self):
        timing=drain.sample_rows(self.before)
        audio=[s for s in timing['samples'] if s['node']=='audio' and s['codec']=='lpcm']
        result=clock.characterize(self.before,[audio[0],audio[2]])
        self.assertEqual(result['adjacent'],0)
        self.assertEqual(result['signature_hits'],0)
        self.assertFalse(drain.sample_rows(self.before.replace('P1sample: node=audio','P1sample: X',1))['complete'])
    def test_real_clock_after_fix(self):
        b=trap.read('20261220T132240Z')[0]
        t=b.decode(errors='replace').replace('\r','')
        g=drain.inspect(t)
        self.assertTrue(g['timing']['complete'])
        r=clock.characterize(t,g['timing']['samples'])
        self.assertTrue(r['clock_enabled'] and r['time_fields_consistent'])
        self.assertEqual((r['observed_pcm'],r['maximum_samples'],r['negative_pts'],r['signature_hits']),(63,941,0,0))
        self.assertFalse(any(s['media_exit'] or s['timeout'] for s in g['stops']))
        e=g['stops'][1]
        self.assertEqual((e['movie_eod_enter'],e['movie_eod_exit'],e['elapsed_us']),(5,5,184206))
        self.assertIn('movie=1/18910 video=0 audio=0 frames=0 ms=0',t)
    def test_signed_clock(self):
        self.assertEqual(clock.wrap(-87,44100,625,12),20670818)
        self.assertEqual(clock.wrap(-1,44100,625,12),20670819)
        with self.assertRaises(RuntimeError):clock.wrap(1,44100,625,12)
        for t in ('P1aclock: source fill disabled=1 previous=0 tb=625/0\n',
                  'P1aclock: source fill disabled=1 previous=0 tb=125/3\n',
                  'P1aclock: source fill disabled=1 previous=0 tb=625/12\nP1aclock: refused value\n'):
            self.assertFalse(clock.characterize(t,[])['clock_enabled'])
    def test_partial_non_pcm_record(self):
        raw,=trap.read('20261220T133416Z')
        t=raw.decode(errors='replace').replace('\r','')
        timing=drain.sample_rows(t)
        self.assertEqual((timing['complete'],timing['pcm_headers_complete'],timing['unparsed']),(False,True,1))
        r=clock.characterize(t,timing['samples'])
        self.assertEqual((r['observed_pcm'],r['maximum_samples'],r['signature_hits']),(63,941,0))
        for broken in ('P1sample: node=audio n=7','P1sample: n=9',
                       'P1sample: node=movie n=8 P1sample: node=audio n=7'):
            self.assertFalse(drain.sample_rows(t+'\n'+broken+'\n')['pcm_headers_complete'])
