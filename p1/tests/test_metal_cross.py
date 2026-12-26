"""Synthetic transcripts exercise the offline interop decoder, never device evidence."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from test_gl_refresh import transcript
import metal_cross as cross

def sample():
    out=[cross.START]
    for line in transcript().splitlines():
        if line.startswith('$ exec'):continue
        if line.startswith('$ '):
            out+=['$ '+cross.ORDER[int(line.endswith('refresh'))],'P1cross: published=1 identity=1 queue=1']
            continue
        if ' locked=0' in line:
            g,j=(int(t.split('=')[1]) for t in line.split()[1:3])
            n=(128*64,1280*720)[g]*3//2+33*31
            out.append(f'P1cross: group={g} frame={j} checked={n} badY=0 badUV=0 badA=0 advanced=0 wait_us=700')
        out.append(line)
        if line.startswith('P1reuse: end'):
            out.append('P1cross: commits=16 completed=16 errors=0 missing=0 setup=8 runtime=0 code=0')
    return '\n'.join(out+[cross.END])+'\n'

class Interop(unittest.TestCase):
    def test_chain(self):
        d=cross.parse(sample())['interop']
        self.assertTrue(d['stale_reproduced'] and d['refresh_correct'])
        self.assertEqual(d['g7']['metal']['unchanged'],16)
        self.assertEqual(d['refresh']['metal']['checked_bytes'],8*(128*64*3//2+1280*720*3//2+2*33*31))
        self.assertEqual(d['g7']['unsignalled']['old_frame'],16)
        self.assertEqual(cross.parse(cross.START),{})
    def test_wrong_input(self):
        for a,b in [('identity=1','identity=0'),('wait_us=700','wait_us=0'),('advanced=0','advanced=1'),
                    ('commits=16','commits=15'),('completed=16','completed=17'),('badUV=0','badUV=1'),
                    ('missing=0','missing=1'),('frame=3 checked','frame=5 checked'),('checked=13311','checked=13310'),
                    (cross.END,''),('P1cross: published','P1cross: ignored'),('interop g7','interop wrong')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):cross.parse(sample().replace(a,b,1))
    def test_must_correlate(self):
        rows=sample().splitlines()
        a=next(i for i,s in enumerate(rows) if 'badY' in s)
        rows[a],rows[a+1]=rows[a+1],rows[a]
        with self.assertRaises(RuntimeError):cross.parse('\n'.join(rows))
