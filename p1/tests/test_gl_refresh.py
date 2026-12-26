"""A synthetic command transcript exercises the offline decoder only."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gl_refresh

def transcript():
    lines=[]
    for i,name in enumerate(('g7','refresh')):
        lines+=['$ '+gl_refresh.ORDER[i],f'P1reuse: begin build={name} groups=2 rounds=13']
        for g,w,h in ((0,128,64),(1,1280,720)):
            lines.append(f'P1reuse: group={g} w={w} h={h} sy={w} suv={w} sm=64')
            for j in range(13):
                lock=int(j==0 or j%6 in (1,2))
                if i or lock:saved=j
                y,u,v,a=[(31+11*g+19*saved+47*c)%256 for c in range(4)]
                lines.append(f'P1reuse: group={g} frame={j} locked={lock} rebind={j%2} seed={3*lock} '
                             f'y={y} u={u} v={v} a={a} gl=0 us={450+j}')
        lines.append('P1reuse: end build='+name)
    return '\n'.join(lines+['$ exec /sbin/launchd.ios'])+'\n'

class Refresh(unittest.TestCase):
    def test_seeded_and_retained(self):
        data=gl_refresh.parse(transcript())
        self.assertTrue(data['stale_reproduced'] and data['refresh_correct'])
        self.assertEqual((data['g7']['unsignalled']['old_frame'],data['refresh']['all']['samples']),(16,26))
        self.assertEqual(data['g7']['retained']['wrong'],8)
        change=transcript().replace('y=31 u=78','y=30 u=78',1)
        with self.assertRaises(RuntimeError):gl_refresh.parse(change)
    def test_evidence(self):
        text=transcript()
        for a,b in [('seed=0','seed=3'),('rebind=1','rebind=0'),('sm=64','sm=62'),('gl=0','gl=1'),
                    ('frame=6 ','frame=5 '),('locked=1','locked=0'),('g7 groups=2','g7 groups=1'),
                    ('gl-reuse refresh','gl-reuse other'),('P1reuse: end','[exit status 5]\nP1reuse: end')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):gl_refresh.parse(text.replace(a,b,1))
        with self.assertRaises(RuntimeError):gl_refresh.parse(text+text)
    def test_bad_replacement_is_retained(self):
        raw=transcript()
        head,tail=raw.split('$ '+gl_refresh.ORDER[1])
        tail=tail.replace('y=50 u=97','y=17 u=97',1)
        result=gl_refresh.parse(head+'$ '+gl_refresh.ORDER[1]+tail)
        self.assertFalse(result['refresh_correct'])
        self.assertEqual(result['refresh']['all']['missed'],dict(y=1,u=0,v=0,a=0))
