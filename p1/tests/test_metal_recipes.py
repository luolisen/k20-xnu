"""Replay the real driver trace including both bare and complete descriptors."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import metal_device as m
from metal_recipes import census

class Recipes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=json.loads((m.ROOT/'evidence/p1/metal-device-212.json').read_bytes())
        d=m.PRIVATE/'runs'/cls.report['run']
        data,=m.sequences(m.reads(d,d))
        cls.text=data.decode('utf8','replace').replace('\r','')
    def test_census(self):
        r=m.parse(self.text)
        self.assertEqual(r['recipes'],self.report['recipes'])
        self.assertEqual([r['recipes'][k]['passed'] for k in ('compute','tile','render','blur')],[3,4,21,2])
        self.assertEqual([len(r['bare_descriptors'][k]) for k in ('tile','vertex','color')],[4,6,2])
        self.assertTrue(r['recipes']['all_created'])
        self.assertFalse(r['quartzcore']['all_attempted_passed'])
    def test_damage(self):
        for key,alternate in [('colors=3','colors=1'),('stride=40','stride=64'),('tile=4/4','tile=3/4'),
            ('kind=render','kind=blur'),('valid=1 stride=64','valid=0 stride=64'),
            ('kind=tile name=tile_downsample_2','kind=tile name=tile_downsample_1'),
            ('kind=tile name=tile_downsample_1 ok=1','kind=tile name=tile_downsample_1 ok=0'),
            ('P1qc: closed=1','P1qc: closed=0')]:
            self.assertIn(key,self.text)
            with self.subTest(key=key),self.assertRaises(RuntimeError):census(self.text.replace(key,alternate,1))
