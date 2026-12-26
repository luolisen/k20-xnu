"""Destructive cases only touch temporary, ordinary, same-size sparse files."""
import os,sys,tempfile,unittest,subprocess,secrets,hashlib
from pathlib import Path
from unittest.mock import patch
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import ram,store_transfer as tx,store_recovery as rec
class Transfer(unittest.TestCase):
    def test_readonly_and_bad_targets(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d).resolve()
            src=d/'fixture';src.write_bytes(os.urandom(8192));src.chmod(0o600)
            j=tx.Job('record',src,0,((0,8192),),tx.digest(src)).validate()
            token=secrets.token_hex(16)
            f=d/'test'
            with f.open('xb') as out:out.truncate(j.capacity)
            sign=lambda: self.first(f)
            old=sign()
            exe=tx.compile_job(j,d,token,True,True)
            def run(action,dest=f,data=None):
                return subprocess.run([exe,action,dest],input=data,capture_output=True,timeout=30)
            self.assertEqual(run('inspect').stdout,b'inspected 8192 bytes in 1 ranges\n')
            self.assertNotEqual(run('apply',data=src.read_bytes()).returncode,0)
            self.assertNotEqual(run('unknown').returncode,0)
            self.assertNotEqual(run('verify',src).returncode,0)
            alias=d/'alias';alias.symlink_to(f)
            self.assertNotEqual(run('verify',alias).returncode,0)
            alias.unlink()
            os.link(f,alias)
            self.assertNotEqual(run('inspect').returncode,0)
            alias.unlink()
            self.assertEqual(sign(),old)
            (d/'rw').mkdir(mode=0o700)
            exe=tx.compile_job(j,d/'rw',token,True)
            self.assertNotEqual(run('apply',data=b'!').returncode,0)
            self.assertEqual(sign(),old)
            r=run('apply',data=src.read_bytes())
            self.assertEqual((r.returncode,r.stdout,r.stderr),(0,b'verified 8192 bytes\n',b''))
            self.assertEqual(run('verify').stdout,src.read_bytes())
            self.assertEqual(sign(),src.read_bytes()+bytes(8192))
    @staticmethod
    def first(path):
        with path.open('rb') as f:return f.read(16384)
    def test_transfer_journal(self):
        with tempfile.TemporaryDirectory() as d,patch.object(rec.arc,'shell',return_value='0'*36):
            d=Path(d).resolve()
            job=lambda key:tx.Job(key,d/'fake',0,((0,4096),),'a'*64)
            jobs=tx.install_order([job(n) for n in ('system','seed','record','boot')])
            self.assertEqual([j.name for j in jobs],['boot','system','seed','record'])
            with self.assertRaises(RuntimeError):tx.install_order(jobs[::-1])
            j=rec.Journal(d,'test','A','R',jobs)
            with self.assertRaises(RuntimeError):j.finish()
            for index,x in enumerate(jobs):
                self.assertTrue(j.authorizes(x))
                self.assertFalse(j.authorizes(jobs[(index+1)%len(jobs)]))
                with self.assertRaises(RuntimeError):j.mark(x,'verified')
                j.mark(x,'writing')
                self.assertFalse(j.authorizes(x))
                with self.assertRaises(RuntimeError):j.mark(x,'writing')
                j.mark(x,'verified')
            j.finish()
            self.assertIn('completed',j.doc)
            self.assertEqual(len(j.doc['events']),8)
            self.assertFalse(j.authorizes(jobs[-1]))
    def test_dynamic_frequency_is_opt_in(self):
        original='cpus=7 cpufreq=1 gpu=1 chg=0'
        self.assertEqual(ram.adaptive_args(original),'cpus=7 cpufreq=3 power_policy=1 gpu=1 chg=0')
        for bad in ('cpus=1 cpufreq=1 gpu=1',original+' power_policy=1',original+' cpufreq=1',original.replace('gpu=1','gpu=0')):
            with self.assertRaises(RuntimeError):ram.adaptive_args(bad)
if __name__=='__main__':unittest.main()
