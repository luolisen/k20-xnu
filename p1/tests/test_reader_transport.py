from pathlib import Path
import runpy,sys,unittest
scripts=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(scripts))
retry=runpy.run_path(str(scripts/'verify-apfs.py'))['retry_transport']

class ReaderTransport(unittest.TestCase):
    def test_only_unstarted_rpc(self):
        for method in ('GetRetCode','GetResult'):
            msg='PrlJob_'+method+': Invalid argument. An invalid argument was passed.\n'
            self.assertEqual([retry(i,1,False,msg) for i in range(4)],[True,True,True,False])
            self.assertFalse(retry(0,1,True,msg))
            self.assertFalse(retry(0,0,False,msg))
            self.assertFalse(retry(0,1,False,'Validating root-store\n'+msg))
            self.assertFalse(retry(0,1,False,'fsck error\n'+msg))
            self.assertFalse(retry(0,1,False,''))
