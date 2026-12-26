"""Host-only inputs for the boot evidence verifier and the Mach-O comparer."""
import copy,struct,sys,tempfile,unittest
from pathlib import Path
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P/'scripts'))
import clean_kernel as clean
import store_accept as accept
import store_transfer as tx
import store_recovery as media
class LocalChecks(unittest.TestCase):
    def test_only_uuid(self):
        def image(v):
            return struct.pack('<8I',0xfeedfacf,0x100000c,0,2,1,24,0,0)+struct.pack('<II',27,24)+v*16+b'kernel'
        a=image(b'a');b=image(b'b')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'one';q=Path(tmp)/'two'
            p.write_bytes(a);q.write_bytes(b)
            self.assertTrue(clean.compare_images(p,p)['byte_identical'])
            self.assertEqual(clean.compare_images(p,q)['differing_bytes'],16)
            self.assertTrue(clean.compare_images(p,q)['only_uuid_differs'])
            for v in (b[:-1],b+b'!',b[:-1]+b'X',b[:12]+b'x'+b[13:]):
                q.write_bytes(v)
                self.assertFalse(clean.compare_images(p,q)['equal_outside_lc_uuid'])
        for broken in (bytes(64),a[:49],a[:32]+struct.pack('<II',1,24)+a[40:],
                a[:36]+struct.pack('<I',16)+a[40:],a[:16]+struct.pack('<II',2,48)+a[24:]+a[32:]):
            with self.assertRaises(RuntimeError):clean.uuid_location(broken)
    def test_local_evidence(self):
        data={k:True for k in ('token_match','automatic','loader_bound','system_verified','system_crc_match',
            'private_bus','mounted','springboard','graphics','touch','clock','no_host_payload')}
        data.update({k:False for k in ('data_error','panic','timer_expired','no_data_fallback','automatic_tone',
             'audio_fault','orderly','final_log')})
        data.update(data=[1,2,2097189],io={},boot_method='cold-reset')
        self.assertEqual(accept.validate_session(data,1,False),2)
        for k,v in list(data.items()):
            if isinstance(v,bool):
                with self.assertRaises(RuntimeError,msg=k):accept.validate_session(dict(data,**{k:not v}),1,False)
        for bad in ([],[0,1,2097189],[1,2,0],[1,3,2097189]):
            with self.assertRaises(RuntimeError):accept.validate_session(dict(data,data=bad),1,False)
        with self.assertRaises(RuntimeError):accept.validate_session(data,1,True)
    def test_transaction_evidence(self):
        jobs=[tx.Job('boot',Path('/never-open'),0,((0,4096),),'a'*64)]
        doc=dict(started='20261219T010000Z',completed='20261219T010009Z',
                 plan=media.Journal.plan(jobs),events=[dict(time='20261219T010002Z',op='boot',event='writing'),
                                                      dict(time='20261219T010003Z',op='boot',event='verified')])
        accept.check_journal(doc,jobs)
        for key,v in (('completed','20261219T010000Z'),('events',doc['events'][:1]),('plan',[])):
            with self.assertRaises(RuntimeError):accept.check_journal(dict(doc,**{key:v}),jobs)
        bad=copy.deepcopy(doc);bad['events'][1]['time']='20261219T010001Z'
        with self.assertRaises(RuntimeError):accept.check_journal(bad,jobs)

class RecoveredHistory(unittest.TestCase):
    def setUp(self):
        import json
        a,b='20261220T134808Z','20261220T135352Z'
        self.d=accept.PRIVATE/'runs'/a
        if not (self.d/'kernel.log').is_file():self.skipTest('private historical logs required')
        self.before=accept.live.summary(self.d)
        self.after=accept.live.summary(accept.PRIVATE/'runs'/b)
        self.doc=json.loads((accept.ROOT/f'evidence/p1/store-tail-{a}.json').read_bytes())
        self.op=dict(package=self.doc['package'],operation=self.doc['operation'],slot=self.before['slot'])
    def test_explicitly_separate_history(self):
        with self.assertRaises(RuntimeError):accept.validate_session(self.before,130,True)
        with self.assertRaises(RuntimeError):accept.validate_session(self.after,131,True)
        self.assertEqual(accept.recovered_console(self.d,self.before,130,self.op),self.doc)
        self.assertEqual(accept.verify_successor(self.doc,self.after,self.op,True),132)
        self.assertFalse(self.doc['kernel_tail_recovered'])
        self.assertFalse(self.doc['orderly_banner_observed'])
    def test_reject_recovery_changes(self):
        for diff in (dict(boot_method='unknown'),dict(boot='20261220T135352Z'),dict(audio_fault=True),
                     dict(no_host_payload=False),dict(host_power_ack=True),dict(automatic_tone=True),
                     dict(io={}),dict(orderly=True),dict(data=[130,131,1]),dict(final_log=False)):
            with self.subTest(diff=diff),self.assertRaises(RuntimeError):
                accept.recovered_console(self.d,self.before|diff,130,self.op)
        for changes in (dict(operation='20261220T135352Z'),dict(slot=0),dict(package='20261220T025420Z')):
            with self.subTest(changes=changes),self.assertRaises(RuntimeError):
                accept.recovered_console(self.d,self.before,130,self.op|changes)
            with self.assertRaises(RuntimeError):
                accept.verify_successor(self.doc,self.after,self.op|changes,True)
        for diff in (dict(boot=self.doc['boot']),dict(boot_method='cold-reset'),dict(orderly=False),
                     dict(clean=False),dict(data=[132,133,2097189]),dict(host_power_ack=False),
                     dict(package='20261220T025420Z'),dict(io=self.after['io']|dict(errors=1))):
            with self.subTest(diff=diff),self.assertRaises(RuntimeError):
                accept.verify_successor(self.doc,self.after|diff,self.op,True)
        with self.assertRaises(RuntimeError):
            accept.verify_successor(self.doc,self.after,self.op,False)

if __name__=='__main__':unittest.main()
