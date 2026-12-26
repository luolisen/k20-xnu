"""Recovery checks exercise real Zstandard streams and sparse-file metadata."""
import os,sys,unittest,tempfile,hashlib,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import session_archive as a

class SessionArchive(unittest.TestCase):
    def test_boundaries(self):
        for k in ('../project/n','work/../project/x','/private/pre-p1/boot','private/history-data/archive.key',
                  'project/a/../b','project/./a','project//x','project','private/store/last-completed.json'):
            with self.subTest(k=k),self.assertRaises(RuntimeError):a.checked_key(k,'project')
        self.assertEqual(a.checked_key('project/p1/构建与复现.md','project').name,'构建与复现.md')
        self.assertEqual(a.checked_key('private/pre-p1/fsc','base').name,'fsc')
    def test_dense_and_sparse(self):
        codec=a.zstandard.ZstdCompressor(level=2,threads=2,write_checksum=True)
        with tempfile.TemporaryDirectory() as t:
            base=Path(t).resolve();src=base/'input'
            with src.open('xb') as f:
                f.write(b'first');f.seek(32*a.MIB);f.write(os.urandom(20000));f.truncate(65*a.MIB)
            for sparse in (False,True):
                row=a.save_file(base,src,codec,sparse)
                if sparse:self.assertLess(a.validate(row),row['size'])
                self.assertEqual(row,a.save_file(base,src,codec,sparse))
                with (base/'copy').open('wb') as dst:a.check_and_copy(base,row,dst)
                self.assertEqual(a.digest(base/'copy'),a.digest(src))
                corrupt=copy.deepcopy(row);corrupt['spans'][0]=(0,row['size']+1,'0'*64)
                with self.assertRaises(RuntimeError):a.validate(corrupt)
                link=base/'link';link.symlink_to(src)
                with self.assertRaises(RuntimeError):a.save_file(base,link,codec)
                link.unlink()
            name=a.object_path(base,row['spans'][0][2]);name.write_bytes(b'')
            with self.assertRaises(RuntimeError):a.check_and_copy(base,row)
    def test_empty_and_overlaps(self):
        r=dict(size=8,mode=0o600,mtime_ns=0,spans=[(0,5,'a'*64),(4,3,'b'*64)],sparse=True)
        with self.assertRaises(RuntimeError):a.validate(r)
        r.update(spans=[],sparse=False)
        with self.assertRaises(RuntimeError):a.validate(r)
        r.update(size=0);self.assertEqual(a.validate(r),0)
        r.update(spans=[(0,1,'../bad')],size=1)
        with self.assertRaises(RuntimeError):a.validate(r)
