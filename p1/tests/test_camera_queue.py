"""Synthetic event ordering only. No device activity or image data."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_queue as q

class CameraQueue(unittest.TestCase):
    def setUp(self):
        self.frames=[[i+1,70+i,100000*i+10000,100000*i,0,0,0,4000,3500000] for i in range(5)]
        self.events=[[i+6,100000*i+20000,100000*i,100000*(i-1) if i else -1,12,33,int(i==0)] for i in range(5)]
        self.raw=''.join('P1src: n=%d seq=%d us=%d pts=%d cpus=%d,%d,%d wall=%d cpu=%d\n'%tuple(f) for f in self.frames)
        self.inputs=''.join('P1sink: frame n=%d us=%d pts=%d display=%d query=%d render=%d changed=%d\n'%tuple(f) for f in self.events)
        self.trace=dict(first_callback=dict(n=1,seq=70,us=10000,parts=dict(stats=2000,controls=2000),
                                             stats_cpu_ns=1500000,controls_cpu_ns=2000000),intervals=[])
    def test_monotonic(self):
        actual=q.source(self.raw,dict(callbacks=5),self.trace)
        events=q.sink(self.inputs)
        self.assertEqual((actual,events),(self.frames,self.events))
        s=q.summarize(actual,events)
        self.assertTrue(s['history_advancing'] and s['single_sink_observed'])
        self.assertEqual((s['history_matches_source'],s['history_changes'],s['input_matches_source']),(4,4,5))
        self.assertEqual(s['max_observed_without_history_change_ms'],100)
        self.assertEqual(s['source_stats_and_controls_by_cpu_samples']['prime']['thread_cpu']['samples'],5)
        drop=q.sink(self.inputs+'P1sink: drop n=11 us=451000\n')
        self.assertEqual(q.summarize(actual,drop)['reported_drops'],1)
    def test_not_continuous(self):
        e=self.events
        e[3][3]=0
        s=q.summarize(self.frames,e)
        self.assertFalse(s['history_advancing'])
        self.assertEqual(s['history_backwards'],1)
        e[3][3]=200000;e[3][6]=1
        self.assertFalse(q.summarize(self.frames,e)['single_sink_observed'])
        for r in e:r[3]=-1
        self.assertIsNone(q.summarize(self.frames,e)['max_observed_without_history_change_ms'])
        for r in e[1:]:r[3]=0
        s=q.summarize(self.frames,e)
        self.assertFalse(s['history_advancing'])
        self.assertEqual((s['observed_ge250_ms'],s['max_observed_without_history_change_ms']),(1,300))
    def test_reject_incomplete(self):
        for a,b in [('n=3 ','n=4 '),('n=3 ','n=x '),('seq=70','seq=65'),('cpus=0','cpus=7'),
                    ('us=110000','us=6000'),('wall=4000','wall=5000'),('cpu=3500000','cpu=123456')]:
            with self.subTest(a=a,b=b),self.assertRaises(RuntimeError):
                q.source(self.raw.replace(a,b,1),dict(callbacks=5),self.trace)
        for a,b in [('n=7','n=8'),('us=120000','us=5000'),('frame','drop'),('changed=1','changed=2'),
                    ('display=-1','bad=0')]:
            with self.subTest(a=a,b=b),self.assertRaises(RuntimeError):q.sink(self.inputs.replace(a,b,1))

    def test_history_from_a_prior_session(self):
        for r in self.frames:r[3]+=1000000
        for r in self.events:r[2]+=1000000
        self.events[1][3]=800000
        for r in self.events[2:]:r[3]+=1000000
        s=q.source_history(self.frames,self.events)
        self.assertEqual(s['noncurrent'],[dict(event=7,pts_us=800000,before_first_current=True)])
        self.assertEqual((s['current_changes'],s['first_current_ms'],s['max_current_interval_ms']),(3,200,100))
        self.events[4][3]=800000
        self.assertFalse(q.source_history(self.frames,self.events)['noncurrent'][-1]['before_first_current'])
        self.frames[1][3]=self.frames[0][3]
        with self.assertRaises(RuntimeError):q.source_history(self.frames,self.events)

    def test_wait_inside_sink(self):
        # Captured field boundaries from trial 105. No inference about
        # sensor output is made from this timeline pair.
        fragment=('hakios: camera: P1sink: frame n=883 us=195933308 pts=195893766 display=195693936 '
                  'query=10 render=123tl: w 1748 0x80000001 0 at 195933481\n changed=0\n'
                  'tl: w 1748 0x80000000 0 at 195937095\n')
        nxt='P1sink: frame n=884 us=196000000 pts=195960000 display=195755000 query=10 render=100 changed=0\n'
        interruptions=[]
        rows=q.sink(fragment+nxt,interruptions)
        self.assertEqual(rows[0],[883,195933308,195893766,195693936,10,123,0])
        self.assertEqual(interruptions,[dict(n=883,id=1748,begin_us=195933481,end_us=195937095)])
        for a,b in [('1748','1760'),('80000001','80000000'),('80000000','80000001'),
                    ('195933481','195933320'),('195937095','195933480'),('195937095','196000000'),
                    ('changed=0','changed=8'),('n=884','n=882'),('render=123','render=x')]:
            with self.subTest(a=a,b=b),self.assertRaises(RuntimeError):q.sink((fragment+nxt).replace(a,b,1))
        with self.assertRaises(RuntimeError):q.sink(fragment)

    def test_source_split_at_wait(self):
        prefix='tl: s 354 at 111067299\n'
        fragment=('hakios: camera: P1src: n=1 seq=79 us=111069787 pts=111026129 cpus=6,2,2 '
                  'wall=136tl: w 354 0x80000000 0 at 111069806\n22 cpu=12306719\n')
        tail=('hakios: camera: Raphael frame timing: sequence=79 read=22.49 stats=8.45 control=5.18 '
              'metadata=0.06 lock-wait=0.00 outputs=13.44 total=49.61 ms graph=1 delivered=1\n'
              'tl: v 354 ready 111070244 shown 111070244 done 111082122\n')
        raw=prefix+fragment+tail
        trace=dict(first_callback=dict(n=1,seq=79,us=111069787,parts=dict(stats=8446,controls=5176),
            stats_cpu_ns=8000000,controls_cpu_ns=4306719),intervals=[])
        notes=[]
        parse=lambda data:q.source(data,dict(callbacks=1),trace,notes)
        self.assertEqual(parse(raw)[0][-2:],[13622,12306719])
        self.assertEqual(notes,[dict(n=1,seq=79,id=354,at_us=111069806,wall_us=13622)])
        for a,b in [(' s 354',' s 353'),('111067299','111069900'),('111069806','111069780'),
                    (' ready 111070244',' ready 111069800'),('8.45','8.46'),('354 0x','356 0x'),
                    ('sequence=79','sequence=78'),('delivered=1','delivered=2'),('wall=136','wall=13')]:
            with self.subTest(a=a,b=b),self.assertRaises(RuntimeError):parse(raw.replace(a,b,1))

    def test_interleaved_109(self):
        a=('hakios: camera: P1sink: frame n=94 us=101516634 pts=101465725 display=101266976 '
           'tl: w 383 0x80000001 0 at 101516797\nquery=9 render=115 changed=0\n'
           'tl: w 383 0x80000000 0 at 101525939\n'
           'P1sink: frame n=95 us=101573176 pts=101531918 display=101332997 query=8 render=116 changed=0\n')
        b=('tl: v 641 ready 109130024 shown 109130024 done 109146653\n'
           'tl: s 642 at 109188894\n'
           'hakios: camera: P1sink: frame n=183 us=109229046 pts=109172691 display=108973208 query=12 render=169'
           'tl: v 642 ready 109212756 shown 109212756 done 109229269\n changed=0\n'
           'tl: v 643 ready 109243189 shown 109243189 done 109245819\n'
           'P1sink: frame n=184 us=109284680 pts=109238531 display=109039484 query=9 render=163 changed=0\n')
        w=[];s=[]
        self.assertEqual(q.sink(a,w,s)[0][-3:],[9,115,0])
        self.assertEqual(q.sink(b,w,s)[0][-3:],[12,169,0])
        self.assertEqual(([r['id'] for r in w],[r['id'] for r in s]),([383],[642]))
        for raw,old,new in [(a,'w 383','w 384'),(a,'render=115','render=915'),(a,'query=9',''),
             (b,'v 641','v 640'),(b,'v 643','v 644'),(b,'s 642','s 641'),(b,'109229269','109229050'),
             (b,'109188894','109222222'),(b,'109284680','109229269'),(b,'n=184','n=185')]:
            with self.subTest(old=old),self.assertRaises(RuntimeError):q.sink(raw.replace(old,new,1))

    def test_completed_wait_110(self):
        raw=('tl: v 972 ready 111426243 shown 111426243 done 111434564\n'
             'tl: s 973 at 111444109\n'
             'hakios: camera: P1sink: frame n=329 us=111449913 pts=111362282 display=111195507'
             'tl: w 972 0x80000000 0 at 111450096\n query=10 render=130 changed=0\n'
             'tl: v 973 ready 111445670 shown 111445670 done 111451136\n'
             'P1sink: frame n=330 us=111500000 pts=111400000 display=111220000 query=9 render=135 changed=0\n')
        notes=[]
        self.assertEqual(q.sink(raw,notes)[0][3:], [111195507,10,130,0])
        self.assertEqual(notes[0]['id'],972)
        for a,b in [('v 972','v 971'),('v 973','v 974'),('s 973','s 972'),('w 972','w 973'),
                    ('111450096','111449999'),('111450096','111451136'),('n=330','n=331')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):q.sink(raw.replace(a,b))
