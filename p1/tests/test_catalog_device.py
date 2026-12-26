"""Only anonymous, structured counters may leave the private USB captures."""
import sys,unittest,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import catalog_device as c
class CatalogDevice(unittest.TestCase):
    def test_storefront_context(self):
        from catalog_product import storefronts
        start=('P1gate: phase=1 ready=1 attempt=1\n'
               'P1store: begin=1 bundle=0 app=0 main=1\nP1product: begin=1 main=1 present=0\n')
        legacy='P1store: api=0 present=0 region=0 identifier=0 exception=0 ms=3\n'
        current='P1store: api=1 present=1 region=1 identifier=1 exception=0 ms=83\n'
        end='P1product: done=0\nP1store: finished=3 turns=2 guard=1 route=1 ms=45012\n'
        def run(t):
            return storefronts(t,{1:True},[{},dict(ms=45011)])['storefront_comparison']
        text=start+legacy+current+end
        self.assertTrue(run(text)['main_queue_drained'])
        self.assertTrue(run(start+current+legacy+end)['both_finished'])
        self.assertFalse(run(start+legacy+end.replace('finished=3','finished=1'))['both_finished'])
        for bad in (text+end,start+current+current+end,start+end,text.replace('bundle=0','bundle=2'),
                    text.replace('region=0','region=1'),text.replace('ms=3','ms=99999'),
                    text.replace('ms=83','country=1 ms=83'),text.replace('ms=45012','ms=1')):
            with self.assertRaises(RuntimeError):run(bad)
    def test_product(self):
        def gate(i):
            return (self.line(i*15).replace('P1catalog','P1ready')+
                    f'P1bag: round={3*i} document=1\n'+
                    self.line(i*15+1).replace('P1catalog','P1ready')+
                    f'P1gate: phase={i} ready=1 attempt=1\n')
        launch='P1catalog: open guard=1 en0=1\n'
        note=('P1product: begin=1 main=1 present=0\n'
              'P1product: done=1 loaded=0 main=1 exception=0 guard=1 route=1 domain=2 code=-1001 underlying=0 cause=0 ms=3210\n')
        s=gate(0)+launch+gate(1)+note
        doc=c.parse(s)['product']
        self.assertEqual(doc['completion']['error_family'],'NSURLError')
        self.assertFalse(doc['information_loaded'])
        self.assertFalse(doc['controller_presented'])
        self.assertTrue(c.parse(s.replace('loaded=0','loaded=1').replace('domain=2 code=-1001','domain=0 code=0'))['product']['information_loaded'])
        self.assertFalse(c.parse(s.split('P1product: done=')[0])['product']['information_loaded'])
        for a,b in (('document=1','document=0'),('header=1','header=0'),('item=1','item=0'),
                    ('attempt=1','attempt=2'),('loaded=0','loaded=1'),('http=200','http=403'),
                    ('done=1 loaded','done=0 loaded'),('phase=1','phase=0'),('begin=1','begin=0'),
                    ('present=0','present=1'),('domain=2','domain=78')):
            with self.subTest(field=a),self.assertRaises(RuntimeError):c.parse(s.replace(a,b))
        with self.assertRaises(RuntimeError):c.parse(launch+gate(0)+gate(1)+note)
        self.assertFalse(c.parse('P1gate: phase=0 ready=0 attempt=0\n')['product']['url_requested'])
    def line(self,i):
        return (f'P1catalog: round={i//5} site={i%5} done=1 err=0 http={403 if i%5==3 else 200} bytes=500 '
                'limit=0 dns=1 conn=1 tls=1 response=1 header=1 plist=0 json=1 item=1 ms=7\n')
    def test_structured_results(self):
        rows=''.join(self.line(i) for i in range(15))+'P1catalog: path-end\n'
        info=c.parse(rows+'P1catalog: storefront present=0 region=0 identifier=0\n')
        self.assertTrue(info['complete_sequence'])
        self.assertEqual(info['pages_item_count'],3)
        self.assertEqual(info['bag_header_count'],3)
        self.assertEqual(info['account_host_head_status'],[403]*3)
        self.assertEqual(info['storefront'],[dict(present=0,region=0,identifier=0)])
        self.assertFalse(info['credentials_tested_by_probe'] or info['downloads_tested_by_probe'])
        self.assertFalse(c.parse(rows.replace(self.line(1),''))['complete_sequence'])
        for wrong in ('done=0','err=-1','limit=1','response=0','json=0','item=0','http=404'):
            short=wrong.split('=')[0]
            bad=self.line(1).replace(next(x for x in self.line(1).split() if x.startswith(short+'=')),wrong)
            self.assertEqual(c.parse(bad)['pages_item_count'],0)
        for order in ((0,0),(1,0),(4,3)):
            with self.assertRaises(RuntimeError):c.parse(''.join(self.line(i) for i in order))
    def test_privacy(self):
        t=('P1ids: stock bundle mount=1 executable=1\np1ui-owner: guarded RAM input ready\n'
           'p1ui-owner: touch tracing off\nSuccessfully spawned identityservicesd[123]\n'
           'failed lookup: name = com.apple.identityservicesd.embedded.auth, unknown\n'
           'com.apple.akd [41]) exited due to exit(0)\ncom.apple.akd [42]) exited due to SIGTRAP\n'
           'tl: p 991234567 456\nprivate-user@example.invalid FAKE-SECRET\n')
        doc=c.parse(t)
        self.assertTrue(doc['overlay_verified'] and doc['trace_disabled'] and doc['guarded'])
        self.assertEqual(doc['services']['identityservicesd']['spawned'],1)
        self.assertEqual(doc['services']['akd']['abnormal_exits'],1)
        self.assertEqual(doc['embedded_lookup_failures'],1)
        self.assertEqual(doc['position_records'],1)
        for token in ('991234567','FAKE-SECRET','private-user','example.invalid'):
            self.assertNotIn(token,json.dumps(doc))
