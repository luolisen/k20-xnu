import json,os,struct,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tavil_inputs as t
import vendor_read as v
from field_link import reads

class TestBoardAudio(unittest.TestCase):
    def test_adsp_service(self):
        hello='adsp: qrtr: HELLO FROM NODE 5; ours to it: SENT\n'
        svc='adsp: qrtr: a service: 769 (0x301), version 1, instance 0, at node 5 port 12\n'
        p=dict(service=769,version=1,instance=0)
        self.assertTrue(t.advertisement(hello+svc,p)['matched'])
        for bad in (svc,hello+svc*2,hello*2+svc,hello+svc.replace('node 5','node 6'),
                    hello+svc.replace('0x301','0x201'),hello+svc.replace('version 1','version 2'),
                    hello+svc.replace('instance 0','instance 1'),hello+svc.replace('port 12','port 0')):
            with self.assertRaises(RuntimeError):t.advertisement(bad,p)
    def test_actual_audio_tree(self):
        path=t.PRIVATE/'pre-p1/live.dtb'
        if not path.exists():self.skipTest('needs local DT')
        dt=t.parse(path.read_bytes())
        def src(p):return t.refs.source(p).read_text(encoding='latin1')
        self.assertEqual(t.nodes(dt,src)['transport'],'SLIMbus NGD')
        for node,key in [(t.BUS,'cell-index'),(t.BUS,'qcom,apps-ch-pipes'),(t.CODEC,'elemental-addr'),
                        (t.CODEC,'qcom,cdc-micbias1-mv'),(t.CODEC,'qcom,cdc-vdd-3v3-voltage'),
                        (t.CARD,'qcom,audio-routing'),(t.CARD,'qcom,tavil-mclk-clk-freq')]:
            saved=dt[node][key];dt[node][key]=bytes([saved[0]^1])+saved[1:]
            with self.assertRaises(RuntimeError):t.nodes(dt,src)
            dt[node][key]=saved
    def test_volume_prefix(self):
        head=bytearray(16384)
        self.assertEqual(v.kind(head),'unknown')
        for where,tag,expected in [(1024,0xe0f5e1e2,'erofs'),(1024,0xf2f52010,'f2fs'),(4096,0x616c4467,'logical-container')]:
            b=head.copy();struct.pack_into('<I',b,where,tag)
            self.assertEqual(v.kind(b),expected)
        head[1080:1082]=b'\x53\xef'
        self.assertEqual(v.kind(head),'ext')
        struct.pack_into('<I',head,8192,0x616c4467)
        self.assertEqual(v.kind(head),'logical-container')
        with self.assertRaises(RuntimeError):v.kind(head[:8192])
        for partition in ('boot','userdata','fsg','modemst1','modemst2','persist'):
            with self.assertRaises(RuntimeError):v.geometry(partition)
    def test_fixed_volume_stream(self):
        sample=bytearray(1<<20)
        sample[1080:1082]=b'\x53\xef'
        sha=hashlib.sha256(sample).hexdigest()
        replies=['/dev/block/sde53','100 1048576 4096','','','1',sha,sha,'1']
        def deliver(argv,*,stdin,stdout,stderr,timeout):
            self.assertEqual(argv[:4],['adb','-d','shell','-T'])
            self.assertEqual(argv[4],'dd if=/dev/block/sde53 bs=1048576 count=1 2>/dev/null')
            stdout.write(sample)
            return SimpleNamespace(returncode=0,stderr=b'')
        with tempfile.TemporaryDirectory() as td,patch.object(v,'geometry',return_value=('sde53',100,len(sample))), \
                patch.object(v.arc,'shell',side_effect=replies),patch.object(v.rescue,'query',return_value=sample[:16384]), \
                patch.object(v.subprocess,'run',side_effect=deliver):
            dst=Path(td).resolve()
            out=v.acquire(dst,'vendor')
            self.assertEqual(out['sha256'],sha)
            self.assertEqual((dst/'vendor.img').read_bytes(),sample)
    def test_guard_chronology(self):
        with tempfile.TemporaryDirectory() as root:
            d=Path(root).resolve()
            path=d/'log';path.mkdir()
            def stamp(name,n):
                p=d/name;p.touch()
                os.utime(p,ns=(n*10**9,n*10**9))
                if name!='kernel.log':os.link(p,path/name)
                return p
            stamp('live-0005.log',2)
            guard=stamp('before-stop.log',3)
            stamp('kernel.log',4)
            with self.assertRaises(RuntimeError):reads(path,d)
            (d/'returned-store.json').touch()
            self.assertEqual(reads(path,d)[-1].name,guard.name)
            os.utime(guard,ns=(1,1))
            with self.assertRaises(RuntimeError):reads(path,d)
            (path/guard.name).unlink();(path/guard.name).touch()
            with self.assertRaises(RuntimeError):reads(path,d)
