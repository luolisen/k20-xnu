"""The pipeline census and imported-page readbacks are independent assertions."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import metal_device as m

class MetalDevice(unittest.TestCase):
    def test_replay(self):
        seq=''.join('P1gpu: pass=%d ok=1 result=0 stage=0 steps=6 invalid=0 compute=0 render=0 import=0 us=22341\n'%i for i in range(1,13))
        valid=seq+'P1gpu: completed=12 requested=12\n'
        proof=m.repeats(valid)['repetitions']
        self.assertEqual(proof['verified_samples'],dict(compute=12000,render=768,host_pages=49152))
        for key,value in [('steps=6','steps=5'),('invalid=0','invalid=1'),('compute=0','compute=1'),('pass=2 ','pass=1 '),
                          ('render=0','render=1'),('import=0','import=1'),('us=22341','us=0'),('completed=12','completed=11')]:
            with self.subTest(key=key),self.assertRaises(RuntimeError):m.repeats(valid.replace(key,value,1))
        self.assertEqual(m.repeats(''),{})
        with self.assertRaises(RuntimeError):m.repeats(seq)
        with self.assertRaises(RuntimeError):m.repeats(valid+valid)
        stopped=seq.splitlines()[0].replace('ok=1','ok=0').replace('import=0','import=1')+'\nP1gpu: completed=0 requested=12\n'
        self.assertFalse(m.repeats(stopped)['repetitions']['all_correct'])
    def test_baseline(self):
        import json
        for n in (208,209):
            saved=json.loads((m.ROOT/f'evidence/p1/metal-device-{n}.json').read_bytes())
            d=m.PRIVATE/'runs'/saved['run']
            stream,=m.sequences(m.reads(d,d))
            result=m.parse(stream.decode('utf8','replace').replace('\r',''))
            self.assertTrue(all(saved[k]==v for k,v in result.items()))
            self.assertEqual(result['all_readbacks_passed'],n==209)
            self.assertFalse(result['quartzcore']['all_attempted_passed'])
