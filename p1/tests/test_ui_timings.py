"""Replay actual desktop events, including the rejected initial page guard."""
import re,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from snapshot import PRIVATE
from camera_cycles import sequences
from ui_timings import report,evidence,BEGIN,END

class DesktopTimeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=PRIVATE/'runs/20261220T020627Z'
        if not d.is_dir():raise unittest.SkipTest('private trace 86 absent')
        cls.live=max((b.decode('utf-8','replace').replace('\r','') for b in
            sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))) if b'p1ui: done ' in b),key=len)
    def test_actual_drag(self):
        doc=report(self.live)
        self.assertTrue(doc['verified'])
        self.assertEqual(doc['trace'],[16,16])
        drag=[r for r in doc['motion'] if r['kind']=='drag']
        self.assertEqual(len(drag),3)
        self.assertEqual(drag[0]['present_ms'],208.478)
        self.assertEqual(drag[0]['longest_precommit_ms'],104.601)
        self.assertIn(69.071,[m['elapsed_ms'] for m in drag[0]['methods'] if m['name']=='view_leading'])
        self.assertTrue(all(r['after']==4 and r['contacts_valid'] for r in drag))
    def test_reject_missing_or_duplicate_markers(self):
        for p in [BEGIN,END]:
            with self.assertRaises(RuntimeError):report(p.sub('',self.live,1))
            with self.assertRaises(RuntimeError):report(p.sub(lambda m:m[0]+'\n'+m[0],self.live,1))
        with self.assertRaises(RuntimeError):report(self.live+'\np1ui: trace_dropped=3\n')
    def test_wrong_state_or_touch(self):
        for old,new in [('kind=drag from=3','kind=drag from=4'),('end n=2 to=4','end n=2 to=3'),
                        ('tl: p 1 0 58326 33423 at','tl: p 1 0 58327 33423 at'),
                        ('tl: p 3 0 22937 33423 at','tl: p 3 1 22937 33423 at')]:
            self.assertIn(old,self.live)
            self.assertFalse(report(self.live.replace(old,new,1))['verified'])
    def test_initial_page_rejection(self):
        d=PRIVATE/'runs/20261220T020239Z'
        if not d.is_dir():self.skipTest('private trace 85 absent')
        doc=evidence(d)
        self.assertFalse(doc['verified'])
        self.assertEqual(doc['motion'],[])
        self.assertEqual(doc['page_range'],[(100,101)])
    def test_sidebar_must_stay_hidden_and_precede_gesture(self):
        for old,new in [('still=1','still=0'),('linked=1','linked=0'),('to=0','to=1'),('us=200','us=999999999')]:
            line='p1prepare: linked=1 still=1 us=200 elapsed=300 from=1 to=0\n'
            self.assertFalse(report(line.replace(old,new)+self.live)['verified'])

class BothEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=PRIVATE/'runs/20261220T023505Z'
        if not d.is_dir():raise unittest.SkipTest('private trace 93 absent')
        cls.live=max((b.decode('utf-8','replace').replace('\r','') for b in
            sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))) if b'p1ui: done ' in b),key=len)

    def test_delayed_commit_is_not_censored(self):
        q=report(self.live)
        self.assertTrue(q['verified'] and q['both_edges'])
        self.assertEqual(q['trace'],[25,25])
        self.assertEqual(q['today_preparation'],dict(skipped=True,found=1,loaded=1))
        today=q['motion'][8]
        self.assertEqual((today['kind'],today['longest_precommit_ms'],today['max_ms']),('today',565.463,496.13))
        self.assertGreater(today['precommit_start_ms']+today['longest_precommit_ms'],590)

    def test_overlay_and_full_input_path(self):
        for before,after in [('hidden=0 fraction=1000000 selected=1','hidden=0 fraction=1000000 selected=0'),
                             ('hidden=0 fraction=1000000 selected=0','hidden=1 fraction=1000000 selected=0'),
                             ('tl: p 2 0 57922 33423 at','tl: p 2 0 57923 33423 at')]:
            self.assertIn(before,self.live)
            self.assertFalse(report(self.live.replace(before,after,1))['verified'])
        with self.assertRaises(RuntimeError):report(self.live.replace('installed=25 requested=25','installed=24 requested=25'))
        for gate in ('home=0 recheck=-1','home=1 recheck=0'):
            with self.assertRaises(RuntimeError):report('p1prepare: '+gate+'\n'+self.live)
        good=report('p1prepare: home=1 recheck=1\n'+self.live)
        self.assertEqual(good['preparation']['home_checks'],[1,1])
