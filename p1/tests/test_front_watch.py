from pathlib import Path
import struct,sys,subprocess,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import front_press as press,front_survey as survey,hall_inputs
class Watch(unittest.TestCase):
    def test_ownership_and_edges(self):
        raw=list(press.observed(151))
        values=[s for k,s,q in raw if k=='raised'][:8]
        top,trigger=hall_inputs.config()[9:]
        limits=[abs(a-b)+c for a,b,c in zip(top,trigger,(200,500,500))]
        def target(v):
            a,b,c=[abs(i-j) for i,j in zip(v,top)]
            return a<limits[0] and b<limits[1] and c>limits[2]
        values.append(next(s for k,s,q in raw if k=='down' and target(s)))
        self.assertEqual(len(values),9)
        data=survey.packet()+press.packet()+b''.join(struct.pack('<3h',*v) for v in values)
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'watch'
            subprocess.run(['clang','-O1','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all',P1/'tests/front_watch.c','-o',exe],check=True)
            subprocess.run([exe],input=data,check=True,timeout=8)
class Coverage(unittest.TestCase):
    def test_measured_coverage_and_failures(self):
        import front_watch as w
        self.assertFalse(w.collect(161)['verified_quiet_coverage'])
        r=w.collect(162)
        self.assertTrue(r['verified_quiet_coverage'])
        self.assertEqual([x['samples'] for x in r['observations']],[118,1428,141])
        self.assertEqual(sum(x['other'] for x in r['observations']),1)
        r=w.collect(163)
        self.assertTrue(r['verified_quiet_coverage'])
        self.assertFalse(r['physical_press_tested'])
        b,=w.trap.read(r['run'])
        clip,=w.front.sections(b.decode(errors='replace').replace('\r',''))
        self.assertTrue(w.section(clip)['verified'])
        for a,z in [('top=726','top=725'),('motor=0','motor=1'),('leg=1','leg=0'),
                    ('restored=1','restored=0'),('low=726','low=725'),('gap_ms=17','gap_ms=100'),
                    ('hits=0','hits=1'),('armed cycle=1','armed cycle=2'),('reason=0','reason=2'),
                    ('persistent drain=1','persistent drain=0')]:
            bad=clip.replace(a,z)
            self.assertNotEqual(bad,clip)
            self.assertFalse(w.section(bad)['verified'],a)
