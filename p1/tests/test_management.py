"""Host-only fault injection for power-loss recovery and activation."""
import sys,unittest,tempfile,json,copy,os
from pathlib import Path
from unittest.mock import patch
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_manage as manage,store_recovery as media,store_live as live,store_resume as recover,store_transfer as tx
class Management(unittest.TestCase):
    def test_page_proof(self):
        a=b'a'*8192;b=b'b'*8192;half=a[:4096]+b[4096:]
        self.assertEqual(recover.boot_match(half,a,b,'writing'),'partial')
        self.assertEqual(recover.boot_match(a,a,b,'before'),'original')
        self.assertEqual(recover.boot_match(b,a,b,'after'),'new')
        for actual,stage in ((half,'before'),(half,'after'),(b,'before'),(a,'after'),(a[:-1],'writing'),
                (a[:66]+b[66:],'writing'),(half[:-1]+b'z','writing'),(b,'random')):
            with self.assertRaises(RuntimeError):recover.boot_match(actual,a,b,stage)
    def test_every_interruption_point(self):
        for action,names in [('install',['boot','system','seed','record']),('update',['system','record','boot']),
                             ('select',['boot']),('refresh',['record','boot']),('restore',['restore','boot'])]:
            jobs=[tx.Job(n,Path('dummy'),0,((0,4096),),'a'*64) for n in names]
            with tempfile.TemporaryDirectory() as td,patch.object(media.arc,'shell',return_value='a'*36):
                d=Path(td).resolve()
                j=media.Journal(d,action,'P','A',jobs)
                for k in range(len(jobs)*2+1):
                    doc=json.loads(j.path.read_text());i,pending=media.Journal.progress(doc,jobs)
                    self.assertEqual((i,pending),(k//2,bool(k%2)))
                    bootpoint=names.index('boot')*2
                    self.assertEqual(recover.boot_stage(jobs,i,pending),'before' if k<=bootpoint else 'writing' if k==bootpoint+1 else 'after')
                    j=media.Journal.reopen(j.path,doc,jobs)
                    if k==len(jobs)*2:break
                    self.assertTrue(j.authorizes(jobs[i]))
                    if pending:
                        j.retry=False
                        j.mark(jobs[i],'verified')
                    else:j.mark(jobs[i],'writing')
                    if k<2*len(jobs)-1:
                        with self.assertRaises(RuntimeError):j.finish()
                j.finish()
                with self.assertRaises(RuntimeError):media.Journal.progress(j.doc,jobs)
                j.doc.pop('completed')
                for key,value in [('time',''),('event','verified'),('op','other')]:
                    bad=copy.deepcopy(j.doc);bad['events'][0][key]=value
                    with self.assertRaises(RuntimeError):media.Journal.progress(bad,jobs)
                j.doc['plan'][0]['size']+=4096
                with self.assertRaises(RuntimeError):media.Journal.progress(j.doc,jobs)
    def test_pair(self):
        a=dict(run='A',record=dict(slot=0,generation=1,sector_count=10,partition_sectors=200,store_id='P'))
        b=dict(run='B',parent='A',record=dict(a['record'],slot=1,generation=2))
        manage.verify_pair(a,b);manage.verify_pair(b,a,False)
        for k,v in [('slot',0),('store_id','Q'),('sector_count',9),('partition_sectors',190),('generation',3),('generation',1)]:
            bad=copy.deepcopy(b);bad['record'][k]=v
            with self.assertRaises(RuntimeError):manage.verify_pair(a,bad)
        with self.assertRaises(RuntimeError):manage.verify_pair(a,dict(b,parent='other'))
    def test_monitor_shutdown(self):
        result=dict(final_log=True,orderly=True,clean=True,panic=False,
            io=dict(physical=1,checked=4096,bytes=4096,reads=1,writes=1,flushes=1,errors=0))
        live.clean_stop(result)
        for key in ('final_log','orderly','clean','panic'):
            with self.assertRaises(RuntimeError):live.clean_stop(dict(result,**{key:not result[key]}))
        for key in result['io']:
            with self.assertRaises(RuntimeError):live.clean_stop(dict(result,io=dict(result['io'],**{key:int(not result['io'][key])})))
    def test_only_reuse_verified_inactive_system(self):
        a=dict(run='A',source='this',record=dict(slot=0,generation=1,sector_count=10,partition_sectors=200,
            store_id='P',system_sector=5,system_length=8192,system_sha256='f'*64,crc32=999))
        b=dict(a,run='B',parent='A',record=dict(a['record'],slot=1,generation=2))
        c=dict(a,run='C',parent='B',record=dict(a['record'],generation=3))
        self.assertEqual(manage.reuse_proof(b,c,a)['system_bytes'],8192)
        for k,v in [('slot',1),('generation',3),('generation',4),('system_sha256','a'*64),
                    ('system_length',4096),('system_sector',6),('crc32',777),('store_id','Q')]:
            bad=copy.deepcopy(a);bad['record'][k]=v
            with self.assertRaises(RuntimeError):manage.reuse_proof(b,c,bad)
        for bad in [dict(a,source='other'),dict(a,run='C'),b,c]:
            with self.assertRaises(RuntimeError):manage.reuse_proof(b,c,bad)
        jobs=[tx.Job(n,Path('dummy'),0,((0,4096),),'a'*64) for n in ('system','record','boot')]
        for op,count in [('update',0),('refresh',1),('select',2)]:
            r,w=manage.update_plan(op,jobs)
            self.assertEqual((r,w),(jobs[:count],jobs[count:]))
            with self.assertRaises(RuntimeError):manage.update_plan(op,jobs[::-1])
        with self.assertRaises(RuntimeError):manage.update_plan('install',jobs)
    def test_state_file_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td).resolve();p=d/'record'
            media.write_json(p,{'progress':3});p.chmod(0o600)
            self.assertEqual(manage.load(p),{'progress':3})
            symlink=d/'link';symlink.symlink_to(p)
            with self.assertRaises(RuntimeError):manage.load(symlink)
            p.chmod(0o644)
            with self.assertRaises(RuntimeError):manage.load(p)
if __name__=='__main__':unittest.main()
