"""The vendor endpoint functions are deliberately kept out of motor control."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import hall_replay as h

class Replay(unittest.TestCase):
    def test_two_binaries(self):
        q=h.audit()
        self.assertEqual(q,json.loads((h.ROOT/'evidence/p1/hall-replay.json').read_text()))
        self.assertEqual(q['calls_per_binary'],2913)
        for key,n in [('36',8),('53',128)]:
            a=q['observations'][key]
            self.assertEqual((a['count'],a['bottom'],a['top'],a['matches_position_zero']),(n,n,0,0))
        self.assertFalse(q['device_access'] or q['motion_authorized_by_replay'])
    def test_hash_binding(self):
        for name in h.OBJECTS:
            data=bytearray((h.hall.D/name).read_bytes())
            data[h.OBJECTS[name][2][0]]^=1
            with self.assertRaisesRegex(RuntimeError,'different motor module'):
                h.layout(name,data)
    def test_boundary_and_fallback(self):
        uc=h.engine()
        table=[(i,i,i) for i in range(10)]
        for name in h.OBJECTS:
            vm=h.Replay(uc,name,table)
            def call(k,p,xyz):return vm.run(k,p,xyz,table[0])
            self.assertEqual(call('bottom',0,(3000,4499,3000)),(0,4))
            self.assertEqual(call('bottom',0,(0,4500,0)),(-1,4))
            self.assertEqual(call('top',9,(8,6007,-32768)),(0,4))
            self.assertEqual(call('top',9,(8,6008,8)),(-1,4))
            self.assertEqual(call('top',0,(0,0,0)),(-1,2))
            self.assertEqual(call('position',0,(509,509,-509)),(0,0))
            self.assertEqual(call('position',0,(0,0,-510)),(-1,0))
            self.assertEqual(call('position',10,(0,0,0)),(-1,2))
