"""Replay final USB captures, including the genuine premature stop."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import front_return as r
import front_travel as ft

class Return(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=json.loads((r.ROOT/'evidence/p1/ios-144.json').read_bytes())
        cls.text=(r.PRIVATE/'runs'/cls.report['run']/'kernel.log').read_text(errors='replace')
    def test_interrupted_cycle(self):
        t=(r.PRIVATE/'runs'/r.R142/'kernel.log').read_text(errors='replace')
        a=ft.analyse(t)
        self.assertFalse(a['passed'])
        self.assertEqual(a['legs'][1]['reason'],'field')
        self.assertEqual(a,json.loads((r.ROOT/'evidence/p1/ios-142.json').read_bytes())['hall']['travel'])
        self.assertEqual(r.interruption()['passive']['oem'],dict(bottom=8,position_zero=0,factory_zero=0))
    def test_physical_return(self):
        a=r.result(self.text)
        self.assertTrue(a['passed'])
        self.assertEqual(a,self.report['hall']['return_only'])
        self.assertEqual(a['after']['factory_zero'],8)
        self.assertEqual(a['after']['measured_zero'],0)
        self.assertEqual(a['verified'],12)
    def test_broken_history(self):
        t=self.text
        first,second=[m[0] for m in ft.SAMPLE.finditer(t)][:2]
        for broken in (t.replace(first,''),t.replace(first,first+'\n'+first),
                       t.replace(first,second).replace(second+'\n'+second,second+'\n'+first),
                       t.replace('park=1','park=0'),t.replace('off=1 low=1','off=0 low=1'),
                       t.replace('121208 cutoff','172001 cutoff'),t.replace('valid=12','valid=11'),
                       t.replace('phase=1283,50127,0','phase=1283,0,0'),t+'\npanic(cpu 1'):
            self.assertNotEqual(t,broken)
            self.assertFalse(r.result(broken)['passed'])
