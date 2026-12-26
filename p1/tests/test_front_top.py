import sys,json,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import ram,front_top as f
class Top(unittest.TestCase):
    def test_observation(self):
        doc=f.observation()
        self.assertEqual(doc['top'],8)
        self.assertEqual(doc['range_q10'],[8709,8713])
        self.assertEqual(doc['verified_motion'],80)
        self.assertFalse(doc['preview'])
    def test_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            small=d/'root-device.apfs'
            for k in ('rtc-boot','adaptive-power'):(d/k).touch()
            (d/'from-store.json').write_bytes((f.PRIVATE/'runs'/f.STATIC/'from-store.json').read_bytes())
            (d/'from-top').write_bytes(b'166\n')
            cmd=ram.adaptive_args(ram.ios_args(0,7,small,'panel',False,0,5,3,False,False,0,0,False,2))+' cam_hall=14'
            self.assertEqual(f.args(cmd,d,small),cmd+' p1_from_top=1')
            for arg in ('cam_hall=12','cam_front_session=1','p1_cycle=1','p1_retract=143','p1_from_top=1',
                        'adsp=1','ufs_write=1','p1_bus=1','loader_return_after=40'):
                with self.assertRaises(RuntimeError):f.args(cmd+' '+arg,d,small)
            for flag in ('front-cycle','use-var','retract-only','kernel-from-store','ram-join'):
                (d/flag).touch()
                with self.assertRaises(RuntimeError):f.args(cmd,d,small)
                (d/flag).unlink()
            with self.assertRaises(RuntimeError):f.args(cmd.replace('ufs_write=0','ufs_write=1'),d,small)
            with self.assertRaises(RuntimeError):f.args(cmd,d,d/'root-camfront.apfs')
            (d/'from-top').write_bytes(b'143\n')
            with self.assertRaises(RuntimeError):f.args(cmd,d,small)
    def test_other_runs(self):
        for run in (f.RISE,f.STATIC,f.ret.R142,f.ret.R143):
            self.assertFalse(f.result((f.PRIVATE/'runs'/run/'kernel.log').read_text(errors='replace'))['passed'])
    def test_real_down(self):
        k=(f.PRIVATE/'runs/20261220T141325Z/kernel.log').read_text(errors='replace')
        r=f.result(k)
        self.assertTrue(r['passed'])
        self.assertEqual([v['n'] for v in r['checks']],[32,8,8])
        self.assertEqual(r['projections_verified'],81)
        for old,new in [('leg=1 command=1','leg=0 command=1'),('us=825025 cutoff=0','us=825025 cutoff=1'),
                        ('fault=0','fault=14'),('group=1 i=0 ','group=0 i=0 '),('group=2 i=4 ','group=2 i=3 '),
                        ('group=3 i=7 ','group=3 i=9 '),('top=1 down=1','top=0 down=1'),('off=1 low=1','off=0 low=1')]:
            self.assertIn(old,k)
            self.assertFalse(f.result(k.replace(old,new))['passed'],old)
        self.assertFalse(f.result(k+k)['passed'])
