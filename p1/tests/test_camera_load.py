import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_load as load

class LoadWindows(unittest.TestCase):
    def first(self,n):
        doc=json.loads((load.ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
        d=load.PRIVATE/'runs'/doc['run']
        row=doc['camera_cycles']['cycles'][0]
        for b in load.cycles.sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))):
            t=b.decode('utf8','replace').replace('\r','')
            if v:=load.one(t,row):return t,row,v
        self.fail('no complete preview')
    def test_real_foreground_and_after_resign(self):
        _,_,old=self.first(96)
        self.assertFalse(old['notices'])
        self.assertCountEqual(old['observed_after_active'],load.SERVICES)
        _,_,v=self.first(100)
        self.assertCountEqual([r['service'] for r in v['notices']],load.SERVICES)
        self.assertEqual([(r['callback'],r['span_us']) for r in v['overlaps']],[(52,425622),(53,139346)])
        self.assertEqual(v['overlaps'][0]['serial_wall_us'],276934)
        self.assertNotIn('serial_cpu_ns',v['overlaps'][0])
    def test_untrusted_or_unbracketed(self):
        t,row,_=self.first(100)
        active=t.split(load.BEGIN+'1',1)[1].split('p1camui: begin',1)[1].split('p1camui: end',1)[0]
        m=load.SPAWN.search(active)
        for line in (m.group().replace('because ipc','because unknown'),m.group().replace('spawned destinationd','spawned unrelated'),
                     m.group().replace('destinationd[210]','destinationd[211]')):
            self.assertNotEqual(m.group(),line)
            with self.assertRaises(RuntimeError):load.bracket(active.replace(m.group(),line,1),[])
        with self.assertRaises(RuntimeError):load.bracket(m.group()+'\n'+active,[])
        with self.assertRaises(RuntimeError):load.bracket(active+'\n'+m.group(),[])

    def test_activation_boundary(self):
        doc=json.loads((load.ROOT/'evidence/p1/ios-109.json').read_bytes())
        d=load.PRIVATE/'runs'/doc['run']
        row=doc['camera_cycles']['cycles'][1]
        segment=next(t for b in load.cycles.sequences(sorted(d.glob('live-*.log')))
            if 'K20-P1-camera-cycles-done' in (t:=b.decode(errors='replace').replace('\r','')))
        first=load.one(segment,row)['notices'][0]
        self.assertEqual((first['service'],first['crosses_marker'],first['preceding_swap_us'],
            first['following_swap_us']),('maps.destinationd','begin',99272867,99289477))
        part=segment.split(load.BEGIN+'2',1)[1].split(load.BEGIN+'3',1)[0]
        before,rest=part.split('p1camui: begin',1)
        active,after=rest.split('p1camui: end',1)
        with self.assertRaises(RuntimeError):
            load.bracket(active,[],before.replace('done 99272867','done 99289478',1),after)
