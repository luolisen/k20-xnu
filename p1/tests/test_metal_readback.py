"""The host rejects lost, duplicated, stale and byte-inconsistent GPU output."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import metal_recipes,metal_surface

class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines=['P1surf: begin=1 published=1','P1surf: device=1 identity=1']
        for flush in (1,0):
            for plane in (0,1):
                prefix=f'P1surf: layout={plane} flush={flush}'
                lines.append(prefix+(' planes=2 pitch=192 allocation=24576' if plane else ' planes=1 pitch=320 allocation=12288'))
                for i in range(1,17):
                    h=metal_surface.expected(plane,i)
                    lines.append(prefix+f' frame={i} checked={11718 if plane else 10804} bad0=0 bad1=0 stale=0 guard=0 hash={h} wait_us=1367')
                lines.append(prefix+' result=0')
        lines+=['P1surf: commits=64 completed=64 errors=0 setup_notes=1 runtime_notes=0',
                'P1surf: passed=4 missing=0 problems=1 code=0']
        cls.texture='\n'.join(lines)+'\n'
        lines=[]
        for half in (0,1):
            for w,h in ((32,24),(123,65)):
                key=f'P1blur: half={half} width={w} height={h}'
                for i in range(1,7):
                    lines.append(key+f' round={i} values={w*h*8} bad=0 invalid=0 peak_ppm=488 hash={i} wait_us=224 builds=0 misses=0 driver=0')
                lines.append(key+' finished=6 stage=0')
        cls.blur='\n'.join(lines)+'\nP1blur: attempted=4 correct=4\n'
        cls.recipes={'blur':{'failed':[]}}
    def test_textures(self):
        s=metal_surface.parse(self.texture)['surfaces']
        self.assertTrue(s['all_passed'])
        self.assertEqual(s['readbacks'],64)
        self.assertEqual(s['checked_bytes'],(10804+11718)*32)
        for a,b in [('guard=0','guard=1'),('stale=0','stale=1'),('bad1=0','bad1=1'),
              ('pitch=192','pitch=191'),('completed=64','completed=63'),('frame=2 ','frame=1 '),
              ('hash='+str(metal_surface.expected(0,3))+' ','hash=5 '),('checked=11718','checked=11717'),
              ('flush=1','flush=0'),('device=1','device=0'),('code=0','code=5')]:
            self.assertIn(a,self.texture)
            with self.subTest(field=a),self.assertRaises(RuntimeError):metal_surface.parse(self.texture.replace(a,b,1))
        self.assertEqual(metal_surface.parse(''),{})
    def test_api_absent(self):
        x=('P1surf: begin=1 published=0\nP1surf: device=0 identity=0\n'
           'P1surf: commits=0 completed=0 errors=0 setup_notes=0 runtime_notes=0\n'
           'P1surf: passed=0 missing=0 problems=0 code=5\n')
        self.assertFalse(metal_surface.parse(x)['surfaces']['all_passed'])
    def test_blur(self):
        s=metal_recipes.blur(self.blur,self.recipes)['blur_readback']
        self.assertTrue(s['all_passed']);self.assertEqual(s['draws_checked'],48)
        self.assertEqual(s['values_checked'],(32*24+123*65)*96)
        for a,b in [('invalid=0','invalid=1'),('bad=0','bad=1'),('width=32','width=31'),
            ('round=2','round=3'),('hash=3 ','hash=2 '),('peak_ppm=488','peak_ppm=3001'),
            ('correct=4','correct=3'),('finished=6','finished=5'),('wait_us=224','wait_us=0')]:
            with self.subTest(field=a),self.assertRaises(RuntimeError):metal_recipes.blur(self.blur.replace(a,b,1),self.recipes)
        with self.assertRaises(RuntimeError):metal_recipes.blur(self.blur+self.blur,self.recipes)
    def test_mesh(self):
        mesh=''.join(f'P1mesh: half={half} width={w} height={h} vertices=3\n'
                     for half in (0,1) for w,h in ((32,24),(123,65)))
        self.assertEqual(len(metal_recipes.blur(mesh+self.blur,self.recipes)['blur_readback']['mesh']),4)
        for wrong in (mesh*2,mesh.replace('vertices=3','vertices=6',1),mesh.replace('width=32','width=123',1)):
            with self.assertRaises(RuntimeError):metal_recipes.blur(wrong+self.blur,self.recipes)
    def test_reverse(self):
        rows=self.texture.splitlines()
        output=rows[:2]+['P1surf: directions=2']
        for rev in (0,1):
            for row in rows[2:-2]:
                if ' planes=' in row:output.append(f'P1surf: reverse={rev}')
                output.append(row+(f' advanced={rev}' if ' frame=' in row else ''))
        output+=['P1surf: unanswered=0 priority=0 background=0 binary=0 layouts=1 other=0 detail=0',
                 rows[-2].replace('=64','=128'),rows[-1].replace('passed=4','passed=8')]
        src='\n'.join(output)+'\n'
        obj=metal_surface.parse(src)['surfaces']
        self.assertTrue(obj['all_passed'])
        self.assertEqual([c['seed_changes'] for c in obj['cases']],[0]*4+[16]*4)
        self.assertEqual(obj['checked_bytes'],1441408)
        for a,b in [('layouts=1','layouts=2'),('advanced=1','advanced=2'),('reverse=0','reverse=1'),
                    ('directions=2','directions=1'),('passed=8','passed=4'),('detail=0','detail=2')]:
            with self.subTest(field=a),self.assertRaises(RuntimeError):metal_surface.parse(src.replace(a,b,1))
    def test_attachment(self):
        src=('P1tap: half=0 width=32 height=24 round=1 pass=1 x=0 y=0 c=3 got=15360 expected=15360 local=15360 local_ppm=0 bad=0 invalid=0\n')
        src+=src.replace('pass=1','pass=2')
        cases=[dict(rounds=[dict(half=0,width=32,height=24,round=1,values=32*24*8,bad=0,invalid=0,peak_ppm=0)])]
        self.assertEqual(metal_recipes.taps(src,cases)['per_pass'][0]['expected_value'],1.0)
        for a,b in [('pass=2','pass=1'),('expected=15360','expected=15359'),('c=3','c=0'),('x=0','x=32'),
                    ('local_ppm=0','local_ppm=8000'),('bad=0','bad=1'),('got=15360','got=15350')]:
            with self.subTest(field=a),self.assertRaises(RuntimeError):metal_recipes.taps(src.replace(a,b,1),cases)
