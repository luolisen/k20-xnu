import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_qos as q

class CameraWorkerClock(unittest.TestCase):
    def docs(self):
        return [json.loads((q.ROOT/f'evidence/p1/{name}-102.json').read_bytes())
                for name in ('ios','camera-latency','camera-load','camera-health','camera-display')]
    def test_unmodified_worker(self):
        d=self.docs();out=q.summarize(102,*d)
        self.assertEqual((out['current'],out['ge100_ms'],out['excess_over_100_ms']),(21,22,415.467))
        self.assertEqual(out['cycles'][0]['max_serial_wall_minus_cpu_us_in_long_intervals'],157084.677)
        self.assertEqual(out['cycles'][0]['long_intervals_at_notices'],4)
        for k,val in [('stable',False),('result',1),('measured',False),('current',25)]:
            d=self.docs();d[1]['cycles'][1]['worker'][k]=val
            with self.assertRaises(RuntimeError):q.summarize(102,*d)
        d=self.docs();d[3]['cycles'][2]['session']+=1
        with self.assertRaises(RuntimeError):q.summarize(102,*d)
    def test_volume_difference(self):
        t1=q.manifest(q.POOL/self.docs()[0]['root_sha256'])
        t2={**t1,q.MEDIA:(t1[q.MEDIA][0],'different')}
        q.match(t1,t2)
        for key in ['bin/cam-clock','etc/rc.jobs','lib/libp1.camera-health.dylib']:
            bad=t2.copy();bad.pop(key)
            with self.assertRaises(RuntimeError):q.match(t1,bad)
        with self.assertRaises(RuntimeError):q.match(t1,t1)
        with self.assertRaises(RuntimeError):q.match(t1,{**t2,q.MEDIA:(0,'bad')})
