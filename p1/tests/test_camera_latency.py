"""The diagnostic must explain every reported long interval without double counting."""
import json,re,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_latency as l

class CallbackLatency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc=json.loads((l.ROOT/'evidence/p1/ios-99.json').read_bytes())
        cls.d=l.PRIVATE/'runs'/doc['run'];cls.cam=doc['camera_cycles']
        cls.row=cls.cam['cycles'][0]
        cls.chunk=next(t for x in l.cycles.sequences(sorted(cls.d.glob('live-*')))
                      if l.live.single(t:=x.decode(errors='replace').replace('\r',''),cls.row))
        cls.block=cls.chunk.split(l.live.BEGIN+'1',1)[1].split('argv[1] = K20-P1-camera-',1)[0]
    def test_real_long_intervals(self):
        out=l.replay(self.d,self.cam)
        stored=json.loads((l.ROOT/'evidence/p1/camera-latency-99.json').read_bytes())
        self.assertEqual(out,{k:stored[k] for k in out})
        self.assertEqual((out['callbacks'],out['ge100_ms'],out['ge250_ms']),(1855,24,0))
        self.assertEqual(out['dominant_counts'],dict(stats=1,read_wait=10,render=13))
        self.assertEqual([r['intervals'][0]['n'] for r in out['cycles']],[3,3,3])
        self.assertEqual(max(e['parts']['stats'] for row in out['cycles'] for e in row['intervals']),203091)
        self.assertEqual(sum(r['first_callback']['parts']['prior_tail'] for r in out['cycles']),0)
    def test_refuse_incomplete_phases(self):
        events=l.parse(self.block,self.row)
        self.assertEqual(len(events),11)
        line=list(l.LINE.finditer(self.block))[2].group()
        for a,b in [(line,''),(line,line+'\n'+line),('n=3 seq=76','n=1 seq=76'),('n=3 seq=76','n=3 seq=73'),
                    ('us=113012346','us=112738038'),('step=1 refusals=0','step=1 refusals=1'),
                    ('span=248557','span=158557'),('parts=33,0,','parts=0,0,'),('parts=33,0,','parts=-1,0,'),
                    ('us=122534097','us=122535097')]:
            self.assertIn(a,self.block)
            with self.subTest(change=b[:25]),self.assertRaises(RuntimeError):l.parse(self.block.replace(a,b,1),self.row)
        for k in ('gaps_ge100_ms','gaps_ge250_ms','max_gap_ms'):
            with self.assertRaises(RuntimeError):l.parse(self.block,{**self.row,k:self.row[k]+1})
        with self.assertRaises(RuntimeError):l.parse(self.block,self.cam['cycles'][1])
    def test_worker_pairs(self):
        events=l.parse(self.block,self.row)
        head='P1cpu: worker previous=21 requested=25 result=0 current=25\n'
        def line(e):
            return ("P1cpu: n={n} seq={seq} us={us} stats_ns=500000 controls_ns=100000 valid=1 qos=25\n").format(**e)
        rows=list(map(line,events));text=head+''.join(rows)+self.block
        good=l.cpu_samples(text,events)
        self.assertTrue(good['measured'] and good['requested_class_observed'] and good['stable'])
        self.assertEqual(events[1]['serial_wall_minus_cpu_us'],24358)
        altered=l.cpu_samples(text.replace('qos=25','qos=21',1),events)
        self.assertFalse(altered['stable'])
        failed=text.replace('stats_ns=500000 controls_ns=100000 valid=1','stats_ns=0 controls_ns=0 valid=0',1)
        self.assertFalse(l.cpu_samples(failed,l.parse(self.block,self.row))['measured'])
        for a,b in [(head,''),(head,head+head),(rows[3],''),(rows[1],rows[0]),('valid=1','valid=0'),
                    ('requested=25','requested=7'),('n=1 seq=74','n=1 seq=75')]:
            with self.assertRaises(RuntimeError):l.cpu_samples(text.replace(a,b,1),l.parse(self.block,self.row))
