import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from account_alert import window

class Alert(unittest.TestCase):
    def test_windows(self):
        a='P1ip: up=1 sent=4 received=7 dropped=0/0\nfailed lookup: name = com.apple.fairplayd,\n'
        b=a+'P1ip: up=1 sent=5 received=9 dropped=0/0\nuser@example.invalid\nsecret marker\n'
        c=b+'failed lookup: name = com.apple.fairplayd.versioned,\n'
        stats=window(a,b,c)
        self.assertEqual([v['fairplayd_lookups_failed'] for v in stats['intervals'].values()],[1,0,1])
        self.assertEqual(list(stats['delta_to_alert'].values()),[1,2,0,0])
        for raw in ('example.invalid','secret marker','failed lookup:','P1ip:'):self.assertNotIn(raw,json.dumps(stats))
        for parts in ((a,a,b),(a,c,b),(a,b,'gap'+c),(b,c,c)):
            with self.assertRaises(RuntimeError):window(*parts)
