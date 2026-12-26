"""No device or network access. Exercise strict ordering, snapshots and evidence boundaries."""
from pathlib import Path
import sys,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import wifi_air as w,field_link as f,stream_device as media

def snap(tx,ack,rx,up=1):
    text=f'P1air: submit={tx} error=0 ack={ack} unack=0 untracked=0 free=0\n'
    for d,n in enumerate((tx,rx)):
        text+=f'P1net: rx={d} unicast={n} group=0 dns4={n} dns6=0 tcp4=0 tcp6=0 ns=0 na=0\n'
    for d,n in enumerate((tx,rx)):
        text+=f'P1ip: rx={d} arp=0/0 dhcp=0 dns={n} syn=0 sa=0 rst=0 data=0 u443=0 err=0 nd=0 other=0\n'
    return text+f'P1ip: up={up} sent={tx} received={rx} dropped=0/0\n'

START=w.START+'\n'
OK='P1path: n=0 site=0 done=1 err=0 http=302 metric=1 dns=1/1 connect=1/1 tls=1/1 response=1 family=4 ms=985\n'
FAIL='P1path: n=1 site=1 done=1 err=-1001 http=0 metric=1 dns=1/0 connect=0/0 tls=0/0 response=0 family=0 ms=7082\n'
UP='P1wifi: link status=1 rssi=-70\n'
DOWN='P1wifi: link status=54 rssi=0\n'

class Air(unittest.TestCase):
    def test_interrupted_keyword(self):
        swap='tl: s 13 at 101\n'
        raw=START+OK.replace('response','r'+swap+'esponse')+'tl: v 13 ready 105 shown 105 done 113\n'
        rows,done=w.requests(raw)
        self.assertFalse(done)
        self.assertEqual(rows[0][0],len(START))
        self.assertEqual(rows[0][1]['interleaved_display_submit'],13)
        self.assertEqual(rows[0][1]['http'],302)
        self.assertEqual(w.separate_path_swaps(raw)[0],START+OK+swap+raw.split('985\n')[1])
        for bad in (raw+swap,raw.replace('v 13','v 14'),raw.replace('esponse','espon'),
                    raw.replace('at 101','at 110'),raw.replace('done 113','done 102'),
                    raw.replace('tl: s','tl: w'),raw.replace('302','3'+swap+'02')):
            with self.assertRaises(RuntimeError):w.requests(bad)

    def test_split_intervals(self):
        t=START+UP+snap(2,2,1)+OK+snap(3,3,2)+snap(40,3,2)+FAIL+DOWN+snap(42,5,3,0)+UP+snap(43,6,5)+snap(45,8,7)
        a=w.analyse(t)
        self.assertEqual((a['snapshots'],a['outside_or_crossing_link'],a['http_responses']),(6,1,1))
        u,v=a['associations']
        self.assertEqual(u['end_status'],54)
        self.assertEqual(u['since_last_increase']['ack']['changes']['submit'],37)
        self.assertEqual(u['since_last_increase']['dns_and_synack']['following_intervals'],1)
        self.assertEqual(u['request_results_logged'],[0,1])
        self.assertEqual(v['changes']['ack'],2)
        self.assertEqual(v['since_last_increase']['ack']['changes']['submit'],0)
        self.assertFalse(a['probe_finished'])
        self.assertEqual([x['last_observed'] for x in a['requests']],['http','resolving'])
    def test_crossing(self):
        a=w.analyse(START+UP+snap(1,0,1).replace('P1ip: up=',DOWN+'P1ip: up=')+UP+snap(5,1,1))
        self.assertEqual(a['outside_or_crossing_link'],1)
        self.assertEqual([x['snapshots'] for x in a['associations']],[0,1])
    def test_reject(self):
        q=snap(5,3,7)
        for bad in (q.split('\n',1)[1],q.replace('rx=1','rx=0',1),q.replace('submit=5','submit=4294967296'),
                    q+snap(7,2,8),q.replace('free=0','free=0!'),q[:-10],q+q[:20]):
            with self.assertRaises(RuntimeError):w.snapshots(bad)
        for bad in (OK+OK,FAIL,OK.replace('metric=1','metric=0'),OK+'P1path: done n=0\n',OK.replace('302','61'),
                    OK.replace('site=0','site=3'),OK+'P1path: done n=1\n'+FAIL):
            with self.assertRaises(RuntimeError):w.requests(START+bad)
    def test_bluetooth_interleaving(self):
        prefix='2026-12-20 08:17:53.600323+0000 bluetoothd[217:3332] [Server.Core] Registering "'
        tail='Tethering Client" profile in NetworkConsumerService'
        sample=snap(5,3,7)
        raw=sample.replace('P1ip: rx=1',prefix+'P1ip: rx=1').replace('P1ip: up=',tail[:20]+'P1ip: up=')+tail[20:]+'\n'
        parsed,n=f.separated(raw)
        self.assertEqual(n,1)
        self.assertEqual(w.snapshots(parsed)[0][3],w.snapshots(sample)[0][3])
        self.assertIn(prefix+tail+'\n',parsed)
        self.assertEqual(len(raw),len(parsed))
        for bad in [raw.replace('profile','bad').replace('ofile in','ofxle in'),raw.replace('Client','X'),
                    raw.replace('bluetoothd','no'),raw.replace('P1ip: up','xP1ip: up'),raw.replace('rx=1 arp','rx=0 arp')]:
            with self.assertRaises(RuntimeError):w.snapshots(f.separated(bad)[0])
        with self.assertRaises(RuntimeError):f.separated(raw.replace('received=7','received=x'))
    def test_graphics_interleaving(self):
        stat='P1gl: frame=2800 live=86 peak=97 capacity=128 created=139 rebound=0 deleted=53 failed=9'
        power='adreno-power: accepted 585 MHz, worked 1857 us in 100718 us'
        raw=stat.replace('failed','f'+power+'\nailed')+'\n'
        parsed,n=f.separated_graphics(raw)
        self.assertEqual((parsed,n),(stat+'\n'+power+'\n',1))
        self.assertEqual(len(parsed),len(raw))
        for bad in (raw.replace('MHz','?'),raw.replace('ailed','xxxx'),raw.replace('1857',''),
                    raw.replace('=9\n','=9extra\n'),raw.replace('\n','\n\n')):
            self.assertEqual(f.separated_graphics(bad),(bad,0))
    def test_empty(self):
        self.assertEqual(w.analyse(START+'P1path: done n=0\n')['requests'],[])
        self.assertFalse(w.analyse('',probe=False)['probe_present'])
        with self.assertRaises(RuntimeError):w.analyse(START,probe=False)
    def test_contiguous_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b=[Path(tmp)/k for k in ('a','b')]
            a.write_bytes(f.cam.LIVE+b'P1link: tick=0 raw\n'+START.encode()+b'unfinished')
            b.write_bytes(f.cam.LIVE+b'later interval only\n')
            t,c=f.continuous([a,b])
            self.assertEqual(c['segments'],2)
            self.assertNotIn('unfinished',t);self.assertNotIn('later',t)
            self.assertFalse(c['entire_live_history'])
    def test_measured_media(self):
        source=f.PRIVATE/'observations/120/log'
        if not source.is_dir():self.skipTest('private trial 120 not mounted')
        t,c=f.continuous(sorted(source.glob('live-*.log'),key=lambda x:int(x.stem[5:])))
        self.assertTrue(c['entire_live_history'])
        self.assertEqual(media.charts(t)['comparisons_per_stage'],1152)
        self.assertEqual(media.audio(t)['amp_starts'],8)
        self.assertEqual(f.parse(t)['associations'][0]['dns']['tx_after_last_rx_sample'],560)
        for old,new in [('diff=0/0/0','diff=1/0/0'),('offset=235584','offset=230464'),
                        ('clip=1 n=7','clip=1 n=8'),('P1av: end clip=0','incomplete')]:
            self.assertIn(old,t)
            with self.assertRaises(RuntimeError):media.charts(t.replace(old,new,1))
        with self.assertRaises(RuntimeError):media.audio(t.replace('playback closed=1','playback closed=0',1))
        with self.assertRaises(RuntimeError):f.parse(t.replace('P1link: tick=1 ','P1link: tick=0 ',1))
