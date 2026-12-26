import sys,unittest,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'scripts')]
import wifi_trace as w,ram
from test_wifi_air import snap,UP,DOWN,OK,FAIL,START

RSN='P1rsn: group=4 pair_ccmp=1 psk=1 sae=0\n'
TARGET='lx: the network that is wanted: an access point on channel 11 (2462 MHz) at -63 dBm, capabilities\n'
WIDTH='lx: the channel is taken, 20 MHz wide around 2462 MHz: 0\n'
CFG='P1txconf: unset=1 limit=0 channel=30 reg=0 kept=0\n'
MG='P1mg: try=1 tx=1 ack=1 unconfirmed=0 freed=0 rx=1 match=1 beacon=2 answer=1\n'
AUTH='lx: AUTHENTICATION: the access point accepts (status 0)\n'
AUDIT='P1suite: matches=1 mhz=2462 group=4 pair=16/1 akm=4/1 caps=0\n'
END='P1wifi: join finished status=0\n'
def status(n,missing=0):
    return f'P1htt: ok={n} discard=1 noack={n*2} postpone=0 unknown={missing} pending=1 peak=7 limit=100 invalid=0\n'

class Trace(unittest.TestCase):
    def test_selection(self):
        p='P1pick: fixed=1 scans=0 found=1 stale=0\n'
        fail=END.replace('status=0','status=2')
        miss='P1pick: fixed=0 scans=3 found=0 stale=0\n'
        self.assertEqual(w.selections(p+TARGET+END+miss+fail)[1]['scans'],3)
        self.assertTrue(w.selections(miss.replace('stale=0','stale=1')+fail)[0]['stale'])
        for bad in (p+END,miss+END,p+p+TARGET+END,TARGET+p+END,p+TARGET+END+p,
                    miss.replace('scans=3','scans=4')+fail,miss.replace('scans=3','scans=2')+fail,
                    p.replace('stale=0','stale=1')+TARGET+END):
            with self.assertRaises(RuntimeError):w.selections(bad)
    def test_phase(self):
        import wifi_phase
        self.assertEqual(wifi_phase.exercise()['cases'],8192)
        msg='P1resp: ignored_auth=1 ignored_assoc=0 answer=2\n'
        reply='lx: ASSOCIATION: THE ACCESS POINT ACCEPTS (status 0)\n'
        s=AUTH+msg+reply+END
        self.assertEqual(w.responses(s)[0]['ignored_auth'],1)
        for bad in (s+msg,AUTH+msg+msg+reply+END,msg+AUTH+reply+END,s.replace('answer=2','answer=1'),
                s.replace('answer=2','answer=0'),s.replace('ACCEPTS','REFUSES')):
            with self.assertRaises(RuntimeError):w.responses(bad)
    def test_regulatory(self):
        import wifi_regulatory
        self.assertEqual(wifi_regulatory.exercise()['usable_by_band'],[11,14])
        a='P1reg: rules=3 band=0 usable=11 total=14 passive=0\n'
        b='P1reg: rules=3 band=1 usable=14 total=27 passive=14\n'
        self.assertEqual(w.regulatory(a+b)[1]['passive'],14)
        for bad in [a,a+a,a+b+a,a+b[:-3],a+b.replace('=27','=12'),a+b.replace('passive=14','passive=16')]:
            with self.assertRaises(RuntimeError):w.regulatory(bad)
    def test_order(self):
        pair=RSN+TARGET+AUDIT+END
        self.assertTrue(w.audit(pair)[0]['consistent_with_selection'])
        self.assertFalse(w.audit(pair.replace('group=4 pair=','group=2 pair='))[0]['consistent_with_selection'])
        self.assertFalse(w.audit('P1suite: matches=0 unavailable=1\n'+END)[0]['available'])
        for bad in (pair+AUDIT,RSN+AUDIT+TARGET+END,pair.replace('16/1','20/1'),pair.replace('16/1','0/1'),
                    pair.replace('caps=0','caps=65536'),pair+pair.replace('=2462','=x'),pair.replace(AUDIT,AUDIT*2)):
            with self.assertRaises(RuntimeError):w.audit(bad)
    def test_management(self):
        s=TARGET+WIDTH+CFG+MG+AUTH+END
        self.assertIsNone(w.management(s)[0]['explicit_limit_dbm'])
        self.assertEqual(w.management(s.replace('unset=1','unset=0'))[0]['explicit_limit_dbm'],0)
        m0=MG.replace('answer=1','answer=0')
        pair=s.replace(MG,m0+MG.replace('try=1 tx=1','try=2 tx=2'))
        self.assertEqual(len(w.management(pair)[0]['samples']),2)
        for bad in (s.replace(MG,MG*2),s.replace('limit=0','limit=4'),s+CFG,s+MG,
                    s.replace('try=1','try=2'),s.replace('answer=1','answer=0'),s.replace(CFG,''),
                    s.replace(AUTH,''),s.replace(WIDTH,''),pair.replace('tx=2','tx=0')):
            with self.assertRaises(RuntimeError):w.management(bad)
    def test_limits(self):
        a,b=status(3)+snap(4,3,3),status(4,1)+snap(5,4,5)
        t=START+UP+a+b+OK
        self.assertEqual(w.windows(t)['intervals'][0]['htt_end']['unknown'],1)
        for bad in [t+status(5),t.replace('peak=7','peak=0'),t.replace('peak=7','peak=101'),t+b+a,
                 START+a+snap(5,4,4),START+status(1)+a,t.replace('unknown=1','unknown=4294967296')]:
            with self.assertRaises(RuntimeError):w.windows(bad)
    def test_windows(self):
        a,b=status(3)+snap(4,3,3),status(7,2)+snap(8,7,5)
        fail2=FAIL.replace('n=1 site=1','n=2 site=2')
        ok3=OK.replace('n=0 site=0','n=3 site=0')
        t=START+UP+OK+a+FAIL+b+fail2+ok3
        r=w.windows(t)['intervals'][0]['runs'][0]
        self.assertEqual((r['consecutive'],r['samples'],r['later_http']),(2,2,True))
        self.assertEqual((r['firmware_delta']['noack'],r['firmware_delta']['unknown']),(8,2))
        z=w.windows(t.replace(b,DOWN+UP+b))['intervals']
        self.assertEqual(len(z),2)
        self.assertFalse(z[0]['runs'][0]['later_http'])
        self.assertTrue(all('delta' not in i['runs'][0] for i in z))
    def test_temporary(self):
        args='wifi=1 wifi_file=0 p1_join=1 ufs_write=0 ipa_preboot=2 modem=0'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            self.assertEqual(ram.wifi_firmware_args(args,d),args)
            (d/'wifi-fw-power').write_bytes(b'auto\n')
            with self.assertRaises(RuntimeError):ram.wifi_firmware_args(args,d)
            for k in ('ram-join','from-store.json','audio-probe'):(d/k).touch()
            self.assertEqual(ram.wifi_firmware_args(args,d),args+' wifi_tx_auto=1')
            for bad in [args+' loader_return_after=30',args+' var_hfs=1',args+' wifi_tx_auto=0',
                        args.replace('modem=0','modem=1'),args.replace('ufs_write=0','ufs_write=1')]:
                with self.assertRaises(RuntimeError):ram.wifi_firmware_args(bad,d)
    def test_power_and_management_driver(self):
        import wifi_power
        result=wifi_power.exercise()
        self.assertEqual(result['auth_cases'],2048)
        self.assertTrue(result['default_unconfigured_with_and_without_tracing'])
    def test_power_versions(self):
        old=b'P1txconf: unset='
        init='P1txinit: unconfigured=1\n'
        new=old+init.encode()
        arg=[b'wifi_tx_auto=1']
        unset=[dict(unset=True)]
        zero=[dict(unset=False)]
        self.assertFalse(w.power_policy(old,[],False,CFG,zero)['unconfigured_by_default'])
        self.assertTrue(w.power_policy(old,arg,True,CFG,unset)['firmware_power_comparison'])
        self.assertTrue(w.power_policy(new,[],False,init+CFG,unset)['unconfigured_by_default'])
        for cases in [(old,[],False,init+CFG,unset),(new,[],False,CFG,unset),
                      (new,[],False,CFG+init,unset),(new,[],False,init+CFG,zero),
                      (new,arg,False,init+CFG,unset),(old,arg*2,True,CFG,unset)]:
            with self.assertRaises(RuntimeError):w.power_policy(*cases)
