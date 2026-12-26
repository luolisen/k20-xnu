"""Replay the measured trial and deliberately corrupt its ordering or timing."""
import copy,json,sys,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'p1/scripts'))
import erm_device
class TestErm(unittest.TestCase):
    def setUp(self):
        d=json.loads((root/'evidence/p1/gnss-device-200.json').read_bytes())['erm_imu']
        self.summary=d['summary']
        self.rows=[]
        for t in d['trials']:
            i=t['trial']
            self.rows.append({k:t[k] for k in ('trial','drive','begin_us','lag','duration')})
            for j,k in enumerate(('accel','gyro')):
                m=t[k]
                self.rows.append(dict(index=i,axis=j,serial=m['serial'],gap=m['gap'],bad=m['bad']))
                for z,v in enumerate(m['windows']):
                    self.rows.append(dict(id=i,sensor=j,phase=z,n=v['n'],sum=v['sum'],peak=v['peak'],at=v['peak_us']))
        self.rows.append(d['counts'])
        self.text='\n'.join('raphael-haptic: '+s for s in
            ['worker done events=6 capped=0 fault=0 PCM=0','ERM configured, standby readback passed','type=0x15 subtype=0x9 writable=1'])
    def test_weak_response(self):
        r=erm_device.evaluate(self.rows,self.text)
        self.assertEqual(r['summary'],self.summary)
        self.assertFalse(r['physical_response'])
        self.assertTrue(all(m['margin']>0 for m in r['summary'].values()))
    def test_integrity(self):
        for n,k,v in [(9,'drive',0),(12,'peak',9999999),(0,'duration',100000),(11,'at',3000),(10,'serial',3001)]:
            rows=copy.deepcopy(self.rows)
            rows[n][k]=v
            with self.assertRaises(RuntimeError):erm_device.evaluate(rows,self.text)
        with self.assertRaises(RuntimeError):erm_device.evaluate(self.rows[1:],self.text)
        with self.assertRaises(RuntimeError):erm_device.evaluate(self.rows,self.text+'\nraphael-haptic: SPMI transfer failed')
    def test_large_and_contaminated(self):
        for n,active in enumerate(erm_device.SCHEDULE):
            if active:self.rows[n*9+3].update(sum=18000,peak=12345)
        self.assertTrue(erm_device.evaluate(self.rows,self.text)['physical_response'])
        for n in (1,2):self.rows[n*9+1]['bad']=1
        self.assertFalse(erm_device.evaluate(self.rows,self.text)['physical_response'])
if __name__=='__main__':unittest.main()
