import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import wifi_bands as b
from test_wifi_air import snap,UP,DOWN

class TestBands(unittest.TestCase):
    def test_auth_timeout(self):
        line=('lx: the network that is wanted: an access point on channel 11 (2462 MHz) at -57 dBm, '
              'capabilities 0x1411; WPA2 PSK and CCMP\n')
        width='lx: the channel is taken, 40 MHz wide around 2452 MHz: 0\n'
        timeout='lx: AUTHENTICATION: NO ANSWER from the access point to three requests (status 0)\n'
        end='P1wifi: join finished status=60\n'
        attempt=line+width+timeout+end
        rows=b.rejected(attempt*3)
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['reason']=='open_system_auth_timeout' and r['before_handshake']
                        and not r['tx_on_air_verified'] and r['width_mhz']==40 for r in rows))
        self.assertNotIn('reason',b.rejected(line+width+end)[0])
        for bad in (attempt.replace('2452','2462'),attempt.replace('status=60','status=61'),
                    attempt.replace(width,''),line+timeout+width+end,attempt.replace(timeout,timeout*2)):
            with self.assertRaises(RuntimeError):b.rejected(bad)
    def test_reject_specific(self):
        line=('lx: the network that is wanted: an access point on channel 11 (2462 MHz) at -55 dBm, '
              'capabilities 0x1411; IT CANNOT BE JOINED: it ciphers frames to everybody with something other than CCMP (TKIP, for old stations), which is not done here\n')
        end='P1wifi: join finished status=45\n'
        rows=b.rejected(line+end+end)
        self.assertEqual(rows[0]['reason'],'unsupported_group_cipher')
        self.assertIsNone(rows[0]['group_suite_type'])
        self.assertEqual(rows[1],{'attempt':1,'status':45})
        self.assertNotIn('reason',b.rejected(line+line+end)[0])
        self.assertFalse(b.rejected(line+end.replace('45','0')))
        cap='P1rsn: group=2 pair_ccmp=1 psk=1 sae=0\n'
        rows=b.rejected(end+cap+line+end)
        self.assertEqual(rows[-1]['group_suite_type'],2)
        self.assertNotIn('group_suite_type',rows[0])
        self.assertEqual(b.suites(end+cap+line+end),[dict(attempt=1,group_suite_type=2,pairwise_ccmp=True,
                offers_psk=True,offers_sae=False,status=45)])
        for s in [cap*2+line,cap,cap.replace('=2','=256')+line,cap.replace('=2','=4')+line,
                  cap.replace('ccmp=1','ccmp=3')+line,line+cap]:
            with self.assertRaises(RuntimeError):b.rejected(s+end)
    def test_pauses(self):
        first=snap(0,0,0)+snap(4,4,0)+snap(5,4,0)+snap(6,5,3)
        t=UP+first+DOWN+snap(9,8,3,0)+UP+snap(15,11,3)+snap(18,13,3)
        x,y=b.pauses(t)
        self.assertEqual((x[0]['start'],x[0]['end'],x[0]['ack'],x[0]['outgoing_dns']),(0,2,4,5))
        self.assertTrue(x[0]['later_unicast'])
        self.assertEqual((y[0]['ack'],y[0]['outgoing_dns'],y[0]['later_unicast']),(2,3,False))
        self.assertEqual(b.pauses(UP+snap(1,0,2)+snap(3,0,2)),[[]])
        self.assertEqual(b.pauses(UP+snap(1,0,2)+DOWN+UP+snap(3,2,2)),[[],[]])
    def test_rates(self):
        target='lx: the network that is wanted: an access point on channel 48 (5240 MHz) at -73 dBm, capabilities\n'
        width='lx: the channel is taken, 80 MHz wide around 5210 MHz: 0\n'
        rate='lx: the driver is told of the association (rates 0xff, HT yes, VHT yes, 2 streams)\n'
        end='lx: THE NETWORK IS JOINED: frames can pass\nP1wifi: join finished status=0\n'
        t=target+width+rate+end
        self.assertEqual(b.describe(target+'P1wifi: join finished status=61\n'+t)[0]['legacy_rate_mask'],255)
        for bad in [t+end,target+t,t.replace('5210','5180'),t.replace('0xff','foo'),width+rate+end]:
            with self.assertRaises(RuntimeError):b.describe(bad)
