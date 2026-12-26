import sys,unittest,plistlib,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import catalog_stock as stock
from catalog_device import stock_lifecycle,parse

class StockCatalog(unittest.TestCase):
    def test_original_and_on_demand(self):
        if not stock.CACHE.is_dir():self.skipTest('original 20F66 required')
        original=stock.verify_stock(stock.CACHE)
        job=plistlib.loads(stock.job())
        self.assertEqual(original|{'Program':'/redwood/sbin/fairplayd.H2'},job|{'KeepAlive':True})
        self.assertNotIn('KeepAlive',job)
        self.assertNotIn('EnvironmentVariables',job)
    def test_partial_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            self.assertFalse(stock.selected(d))
            (d/'sbin').mkdir()
            (d/stock.BINARY).touch()
            with self.assertRaises(RuntimeError):stock.selected(d)
    def test_event_pairing(self):
        def event(pid,time,msg):
            return f'com.apple.xpc.launchd|2026-12-20 17:03:{time} (user/501/com.apple.fairplayd.H2 [{pid}]) <Notice>: {msg}\n'
        def start(pid,t):
            return event(pid,t,f'Successfully spawned fairplayd.H2[{pid}] because ipc (mach)')
        a=start(4,'13.012000')+event(4,'13.025000','exited due to exit(0)')
        b=start(8,'23.045000')+event(8,'23.046000','exited due to SIGABRT')
        doc=stock_lifecycle(a+b)
        self.assertEqual(doc,dict(ipc_launches=2,exit_zero_paired=1,median_runtime_ms=13.0,median_interval_s=10.033,
                                  other_paired_exits=1,unpaired_exits=0,pending=0))
        self.assertEqual(stock_lifecycle(a.replace('fairplayd.H2','fairplayd'))['ipc_launches'],0)
        with self.assertRaises(RuntimeError):stock_lifecycle(a.replace('13.025000','13.002000'))
        with self.assertRaises(RuntimeError):stock_lifecycle(a.replace('H2[4]','H2[5]'))
        self.assertTrue(parse('P1catalog: open guard=1 en0=0\n')['no_route_at_open'])
        self.assertFalse(parse(a)['store_requested'])
