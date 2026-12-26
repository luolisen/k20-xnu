from pathlib import Path
import sys,tempfile,subprocess,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import pdc_refs
class Pdc(unittest.TestCase):
    def test_inputs(self):
        r=pdc_refs.verify()
        self.assertEqual(r['queries'],[34,36,40])
        self.assertEqual([v['nominal_uv'] for v in r['rails'].values()],[880000,1200000])
    def test_wire(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'pdc'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O1',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/pdc.c','-o',exe],check=True)
            self.assertIn('PASS PDC',subprocess.check_output([exe],text=True))
    def test_stationary_audit_replay(self):
        import json
        from snapshot import ROOT,PRIVATE
        doc=json.loads((ROOT/'evidence/p1/ios-71.json').read_bytes())
        raw=(PRIVATE/'runs'/doc['run']/'kernel.log').read_text(errors='replace')
        result=pdc_refs.evidence(raw)
        self.assertEqual(result,doc['registration']['pdc'])
        self.assertNotIn('delayed',result)
        self.assertTrue(result['query_pairs_complete'])
        self.assertEqual(len(result['transactions']),17)
    def test_delayed_state_machine(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'watch'
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-function','-O1',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/pdc-watch.c','-o',exe],check=True)
            raw=subprocess.check_output([exe],text=True)
        self.assertIn('PASS 17 startup, 18 delayed queries, 16 fail-closed cases',raw)
        result=pdc_refs.evidence(raw*2)
        self.assertTrue(result['query_pairs_complete'])
        d=result['delayed']
        self.assertTrue(d['pairs_verified'] and d['stable_platform_unprovisioned'])
        self.assertEqual(d['sub1_promotions'],[2])
        self.assertEqual(d['sub1_active'],[2,3])
        self.assertFalse(d['sub1_pending_listed'])
        self.assertEqual(d,pdc_refs.evidence(raw)['delayed'])
        for old,new in [('ms=15000','ms=14000'),('seq=19','seq=18'),('anchor slot=2','anchor slot=1'),
                        ('round=2 step=1','round=2 step=7'),('waiting=8','waiting=9'),('listed=14','listed=15'),
                        ('seq=20 msg=34','seq=20 msg=35'),('pairs=18 aborted=0','pairs=18 aborted=1'),
                        ('begin round=3','begin round=4'),('p1pdwatch: round=2 step=4','different'),
                        ('complete round=3 pairs=18','complete round=3 pairs=15')]:
            with self.subTest(old=old):
                self.assertIn(old,raw)
                self.assertFalse(pdc_refs.evidence(raw.replace(old,new))['delayed']['pairs_verified'])
        self.assertFalse(pdc_refs.evidence(raw+raw.replace('waiting=8','waiting=0'))['delayed']['pairs_verified'])
    def test_delayed_phone_replay(self):
        import hashlib,json
        from snapshot import ROOT,PRIVATE
        from camera_cycles import sequences
        from ios_images import digest
        doc=json.loads((ROOT/'evidence/p1/ios-98.json').read_bytes())
        d=PRIVATE/'runs'/doc['run']
        self.assertEqual(d.name,'20261220T031756Z')
        self.assertFalse(doc['host_log_complete'])
        for key in ('boot_sha256','host_timeouts','rejected_snapshots','manual_return_seen'):
            self.assertIsNone(doc[key])
        self.assertEqual(digest(d/'ios.xnup'),'adfeb803b6af730756304fa6e72ddc4d58c30f6308c6e67a9524182a69a9126a')
        self.assertEqual(digest(d/'kernel.log'),'424358dd8eb6f5d5654afdc1fa8cdf02b08eaa3014fbf775989c9ce53aa55f29')
        files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
        chain=b''.join(hashlib.sha256(f.read_bytes()).digest() for f in files)
        self.assertEqual(hashlib.sha256(chain).hexdigest(),'f48462198f71292ccde3f59c3ad53963a10fe49d63d140ef5101d3d0518adbc0')
        live,=sequences(files)
        raw=live.decode(errors='replace')
        self.assertEqual((raw.count('p1pdc: pass='),raw.count('p1pdwatch: round=')),(17,18))
        self.assertFalse(pdc_refs.evidence(raw)['delayed']['pairs_verified'])
        tail=(d/'kernel.log').read_text(errors='replace')
        self.assertFalse(pdc_refs.evidence(tail)['delayed']['pairs_verified'])
        proof=pdc_refs.evidence(raw+'\n'+tail)
        self.assertEqual(proof,doc['registration']['pdc'])
        extra=proof['delayed']
        self.assertTrue(extra['pairs_verified'] and extra['sub1_pending_listed'] and
                        extra['stable_platform_unprovisioned'])
        self.assertEqual(extra['sub1_active']+extra['sub1_promotions'],[])
        self.assertFalse(proof['selection_verified'])
        self.assertFalse(doc['registration']['sets'])
        self.assertTrue(doc['manual_return_verified'] and doc['registration']['audit_passed'])
