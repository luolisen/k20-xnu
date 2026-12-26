import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from camera_reopen import ROOT,PRIVATE,cam,switch_times,BEGIN

class Reopen(unittest.TestCase):
    def test_actual_stop_order(self):
        doc=json.loads((ROOT/'evidence/p1/ios-106.json').read_bytes())
        d=PRIVATE/'runs'/doc['run']
        rows=doc['camera_cycles']['cycles']
        text=next(t for b in cam.sequences(sorted(d.glob('live-*.log')))
                  if BEGIN+'1' in (t:=b.decode(errors='replace').replace('\r','')) and 'K20-P1-camera-cycles-done' in t)
        data=switch_times(text,rows)
        self.assertEqual(data['close_to_reopen_ms'],[12582.108,12276.094])
        self.assertEqual(data['additional_stop_calls'],[1,1,1])
        self.assertIsNone(switch_times(text.split(BEGIN+'2',1)[0],rows))
        for a,b in [('p1camclock: close us=128014926','p1camclock: close us=145000000'),
            ('Raphael stream stop complete: 0.03 ms, worker-joined=1',''),
            (BEGIN+'2',BEGIN+'2 '+BEGIN+'2'),('p1camclock: open us=140597034','p1camclock: open us=120597034')]:
            with self.subTest(a=a),self.assertRaises(RuntimeError):switch_times(text.replace(a,b,1),rows)
