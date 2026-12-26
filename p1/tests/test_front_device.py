import json,sys,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import front_device as fd,front_return as repair,front_travel as ft,front_survey as survey
from camera_cycles import sequences

def single(n):
    d=json.loads((fd.ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    path=fd.PRIVATE/'runs'/d['run']
    raw,=sequences(sorted(path.glob('live-*.log')))
    return raw.decode('utf8','replace').replace('\r','')
class CameraSwitch(unittest.TestCase):
    def test_empty(self):
        self.assertFalse(fd.analyse('')['passed'])
    def test_real_switch(self):
        t=single(147);a=fd.analyse(t)
        self.assertTrue(a['passed'] and a['ordered'] and a['pool_shared'])
        self.assertEqual(a['presented_samples'],[5,11,14])
        self.assertEqual([leg['projections_verified'] for leg in a['legs']],[80,81])
        self.assertEqual([s['callbacks'] for s in a['rates']],[75,216,234])
        self.assertFalse(a['render']['tuning'] or fd.analyse(t,tuned=True)['passed'])
    def test_manual_takeover(self):
        a=fd.analyse(single(148),tuned=True)
        self.assertTrue(a['user_took_over'])
        self.assertFalse(a['passed'] or a['legs'] or a['flip_requests'] or a['render']['valid'])
    def test_tuned_output(self):
        t=single(149)
        a=fd.analyse(t,tuned=True)
        self.assertTrue(a['passed'] and a['render']['valid'] and a['render']['tuning'])
        self.assertEqual([v['callbacks'] for v in a['rates']],[71,356,257])
        self.assertEqual(len(a['render']['planes']),12)
        self.assertEqual(a['rates'][1]['max_gap_ms'],68.13)
        first=fd.PLANE.search(t).group()
        for bad in (t.replace(fd.TUNED,'unknown table'),t.replace('cache=1 shading=1','cache=0 shading=1'),
                    t.replace(first,first+'\n'+first),t.replace('callbacks=356','callbacks=300'),
                    t.replace('n=6580 y=','n=6579 y='),t.replace('height=1128 ready=1','height=1128 ready=0')):
            self.assertFalse(fd.analyse(bad,tuned=True)['passed'])
    def test_incomplete_switches(self):
        t=single(147)
        for key in ('p1front: cycle=1 leg=1 ', 'p1front: cycle=1 leg=0 ',
                    'p1flip: send=2 ', 'front=1 back=0 shown=1 sent=1',
                    'front ID probe MATCHED; restore verified','K20-P1-front-complete',
                    'raphael-front: persistent drain=1'):
            with self.subTest(key=key):
                self.assertIn(key,t)
                self.assertFalse(fd.analyse(t.replace(key,''))['passed'])
        line=ft.SAMPLE.search(t).group(0)
        for altered in (t.replace(line,line+'\n'+line),t.replace(line,''),
                        t.replace('p1flip: send=1 ','p1flip: send=2 '),
                        t+'\nraphael-front: persistent DMA fault fsr=1\n',
                        t+'\nraphael-front: emergency sensor reset/DMA halt, memory retained\n',
                        t+'\nRaphael stream join failed: error=1 id=3\n'):
            self.assertFalse(fd.analyse(altered)['passed'])
    def test_no_pool(self):
        a=fd.analyse(single(145),False)
        self.assertEqual(a['graph_order'],[1,2])
        self.assertEqual(a['formats'],[[1,16],[2,18]])
        self.assertFalse(a['passed'] or a['legs'] or a['pool_shared'])
        self.assertEqual(a['faults']['selection'],1)
    def test_parked_drift(self):
        x=single(146)
        a=fd.analyse(x,False)
        self.assertTrue(a['pool_shared'])
        self.assertFalse(a['passed'])
        self.assertEqual(a['legs'][0]['before']['zero'],0)
        self.assertEqual(a['legs'][0]['control']['command'],0)
        row,=ft.receive(ft.GROUP,x)
        tab,offset,gap=repair.geometry()
        v=row[2:]
        self.assertEqual(fd.project(tab,offset,gap,v,False),(234,True,True,True,False))
        uc=repair.hal.engine()
        for name in repair.hal.OBJECTS:
            m=repair.hal.Replay(uc,name,tab)
            self.assertEqual(m.run('bottom',0,v,tab[0]),(0,3))
            self.assertNotEqual(m.run('position',0,v,tab[0])[0],0)
            self.assertNotEqual(m.run('position',0,v,offset)[0],0)
        self.assertFalse(fd.analyse(x)['passed'])
    def test_protrusion(self):
        tab,offset,gap=repair.geometry()
        t=(fd.PRIVATE/'runs'/repair.R143/'kernel.log').read_text(errors='replace')
        points=survey.sequence([tuple(map(int,m)) for m in survey.INITIAL.findall(t)])
        for v in points:
            self.assertFalse(fd.project(tab,offset,gap,v,True)[3])
            self.assertEqual(repair.hal.expected(tab,'bottom',0,v,tab[0])[0],0)
