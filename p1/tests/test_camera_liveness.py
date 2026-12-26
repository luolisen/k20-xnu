"""Recheck the installed-system, RAM-data preview timeline without images."""
import json,re,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from camera_liveness import BEGIN,FIRST,PRIVATE,ROOT,replay,sequences,single,SWAP

class PreviewDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        report=ROOT/'evidence/p1/ios-95.json'
        if not report.exists():raise unittest.SkipTest('preview 95 not archived')
        doc=json.loads(report.read_bytes())
        cls.d=PRIVATE/'runs'/doc['run']
        if not cls.d.is_dir():raise unittest.SkipTest('private preview 95 unavailable')
        cls.cam=doc['camera_cycles']
        cls.row=cls.cam['cycles'][0]
        cls.t=next(s for b in sequences(sorted(cls.d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))
                   if single(s:=b.decode(errors='replace').replace('\r',''),cls.row))

    def test_all_three_live_runs(self):
        q=replay(self.d,self.cam)
        self.assertFalse(q['scene_images'] or q['camera_layer_pixels_measured'] or q['physical_taps_tested'])
        self.assertEqual([r['callbacks'] for r in q['cycles'][:2]],[240,475])
        self.assertEqual([r['preview_display']['swaps'] for r in q['cycles'][:2]],[374,596])
        self.assertEqual((q['cycles'][0]['preview_display']['max_ms'],q['cycles'][1]['max_callback_gap_ms']),(215.078,206.47))
        self.assertEqual(q['callbacks'],sum(r['callbacks'] for r in self.cam['cycles']))

    def test_reject_wrong_lifetime_and_missing_frames(self):
        row=self.row
        for k,v in [('session',77),('cycle',44),('preview_at_stop',0),('worker_join_ms',0)]:
            with self.subTest(key=k):self.assertIsNone(single(self.t,dict(row,**{k:v})))
        at=self.t.index(BEGIN+'1')
        text=self.t[at:]
        for old,new in [(FIRST,''),(FIRST,FIRST+FIRST),('worker-joined=1','worker-joined=0'),
                        (FIRST,FIRST+'\ntl: p 1 0 1200 600 at 4200\n')]:
            self.assertIn(old,text)
            self.assertIsNone(single(text.replace(old,new,1),row))
        first=text.index(FIRST)
        swap=SWAP.search(text,first)
        self.assertIsNotNone(swap)
        self.assertIsNone(single(text[:swap.start()]+swap[0]+'\n'+text[swap.start():],row))
        self.assertIsNone(single(SWAP.sub('',text),row))
