import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import radio_pages as pages
import stream_device as stream

READY='p1ui-owner: guarded RAM input ready\n'
TAKEN='p1ui-owner: physical input, script disabled\n'
def step(i,ok=1):return f'P1page: n={i} allowed={ok}\n'

class RadioPages(unittest.TestCase):
    def test_only_verified_workload(self):
        with tempfile.TemporaryDirectory() as td,patch.object(pages,'P',Path(td).resolve()):
            tree=pages.P/'root';bin=tree/'bin';bin.mkdir(parents=True)
            (tree/'etc').mkdir();action=tree/'etc/rc.jobs'
            probe=pages.P/'out/probes/radio-open';probe.parent.mkdir(parents=True)
            probe.write_bytes(b'test')
            action.write_bytes(pages.NET)
            pages.verify(tree,False)
            with self.assertRaises(RuntimeError):pages.verify(tree,True)
            for n in ('radio-open','battery_test','rwtouch','net-check','stream-test'):
                (bin/n).write_bytes(probe.read_bytes())
            with self.assertRaises(RuntimeError):pages.verify(tree,False)
            with self.assertRaises(RuntimeError):pages.verify(tree,True)
            action.write_bytes(pages.jobs())
            pages.verify(tree,True)
            (bin/'rwtouch').unlink();(bin/'rwtouch').symlink_to(probe)
            with self.assertRaises(RuntimeError):pages.verify(tree,True)
            (bin/'rwtouch').unlink();(bin/'rwtouch').touch()
            (bin/'radio-open').write_bytes(b'different')
            with self.assertRaises(RuntimeError):pages.verify(tree,True)
            (bin/'radio-open').unlink()
            with self.assertRaises(RuntimeError):pages.verify(tree,False)
    def test_scan_windows(self):
        t=READY+step(0)+'K20/P1 WLAN scan status=0 count=2\nP1path: n=2\n'+step(1)+step(2)+step(3)
        r=pages.analyse(t)
        self.assertTrue(r['all_requested'])
        self.assertFalse(r['all_accepted'])
        def confirm(i):
            return step(i)+f'battery_test: SpringBoard was asked to open prefs:root={pages.ROOTS[i]}: it does\n'
        full=READY+''.join(confirm(i) for i in range(4))
        self.assertTrue(pages.analyse(full)['all_accepted'])
        for bad in [full.replace('root=DISPLAY','root=Bluetooth'),full.replace('n=1 allowed=1','n=1 allowed=0')]:
            with self.assertRaises(RuntimeError):pages.analyse(bad)
        self.assertEqual(tuple(v['page'] for v in r['windows']),pages.PAGES)
        self.assertEqual([v['successful_scans'] for v in r['windows']],[1,0,0,0])
        self.assertEqual([v['request_results'] for v in r['windows']],[1,0,0,0])
        self.assertFalse(pages.analyse(READY+step(0))['all_requested'])
        t=READY+step(0)+TAKEN+step(1,0)+step(2,0)+step(3,0)
        self.assertTrue(pages.analyse(t)['physical_takeover'])
        self.assertFalse(pages.analyse(t)['all_requested'])
        for bad in [TAKEN+READY,step(0)+READY,READY+TAKEN+step(0),READY+step(0)+step(0),
                    READY+step(1),READY+step(0,2),READY+TAKEN*2]:
            with self.assertRaises(RuntimeError):pages.analyse(bad)
    def test_fold_limits(self):
        start='P1mono: TFA9874 slot=0 pre_guard_mix=1/2+1/2\n'
        end='P1mono: frames=10 distinct_in=7 unequal_out=0 protected_peak=4096 below=240\n'
        good=stream.mono_report(start,end,10)
        self.assertFalse(good['acoustic_measurement'])
        self.assertEqual(good['distinct_input_pairs'],7)
        for a,b,c in [(start*2,end,10),(start,end*2,10),(start,end,11),(start,'',10)]+[
                (start,end.replace(x,y),10) for x,y in [('=7','=11'),('=0','=1'),('4096','4097'),('240','239')]]:
            with self.assertRaises(RuntimeError):stream.mono_report(a,b,c)
