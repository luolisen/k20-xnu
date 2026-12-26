"""Independent wire fixtures and fault-injected, non-device SMMU tests."""
import contextlib,io,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import sensor_rpc_inputs as rpc,ram
def pack(fmt,*args):return struct.pack('<'+fmt,*args)
ADDR=0x180000000
def fixtures():
    # Offsets calculated from Xiaomi's fixed metadata trailer and 128-byte BALIGN.
    one=bytearray(4096)
    one[:40]=pack('QQIIQQ',ADDR+512,4,1,0,ADDR,4096)
    one[512:516]=pack('I',0x4001)
    yield pack('IIQIIQQ',0,1,0x1012,1,0x10000,ADDR,4096)+one
    many=bytearray(65536)
    for i,(pos,n) in enumerate(((640,16),(768,62000),(62848,16),(62976,256))):
        many[16*i:16*i+16]=pack('QQ',ADDR+pos,n)
        many[64+8*i:72+8*i]=pack('II',1,i)
        first=pos//4096
        many[96+16*i:112+16*i]=pack('QQ',ADDR+4096*first,4096*((pos+n-1)//4096-first+1))
    many[640:656]=pack('IIII',123,0,62000,256)
    many[768:62768]=bytes(i%256 for i in range(62000))
    yield pack('IIQIIQQ',0x4001,1,0x2012,3,0x4020200,ADDR,65536)+many
class SensorRPC(unittest.TestCase):
    def test_wire_and_dma(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);fixture=d/'packets.bin';exe=d/'sensor'
            fixture.write_bytes(b''.join(fixtures()))
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/sensor_rpc.c','-o',exe],check=True)
            self.assertIn('14 write faults, quarantine, attach/next2 packets passed',
                          subprocess.check_output([exe,fixture],text=True))
    def test_real_layout(self):
        info=rpc.verify()
        self.assertEqual(info['board']['iova'],ADDR)
        dt=rpc.board.tree()
        for name,key,value in [
            ('/soc/apps-smmu@0x15000000','reg',b'\0'*16),
            ('/soc/qcom,msm_fastrpc/qcom,msm_fastrpc_compute_cb13','iommus',b'\0'*12),
            ('/soc/qcom,msm_fastrpc/qcom,msm_fastrpc_compute_cb14','dma-coherent',b'1'),
            ('/soc/qcom,msm_fastrpc/qcom,msm_fastrpc_compute_cb15','shared-cb',b'\0'*4),
            (rpc.EDGE+'/qcom,msm_fastrpc_rpmsg','qcom,intents',b'\0'*8)]:
            wrong=dt.copy();wrong[name]={**dt[name],key:value}
            with self.subTest(key=key),self.assertRaises(RuntimeError):rpc.board_session(wrong)
    def test_mode(self):
        parser=ram.argument_parser()
        self.assertEqual(parser.parse_args(['ios','--slpi-rpc']).slpi_survey,4)
        with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
            parser.parse_args(['ios','--slpi-rpc','--slpi-ssc'])
        args=ram.adaptive_args(ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)).split()
        rpc.slpi.profile(args+['p1_slpi=4'],4)
        for bad in ('modem=1','adsp=1','cam=1','ufs_write=1','p1_slpi=4'):
            with self.assertRaises(RuntimeError):rpc.slpi.profile(args+['p1_slpi=4',bad],4)
    def test_real_first_listener(self):
        from slpi_device import PRIVATE,reads,sequences,parse,slpi
        d=PRIVATE/'runs/20261220T183219Z'
        raw,=sequences(reads(d,d))
        text=raw.decode('utf8','replace').replace('\r','')
        fw,_=slpi.verify();z=parse(text,fw,4)
        self.assertTrue(z['rpc']['reverse_request'] and z['rpc']['translation']['retained'])
        self.assertFalse(z['clean_link'] or z['physical_sampling'] or z['rpc']['clean'])
        self.assertEqual(z['rpc']['request']['bytes'],41)
        for left,right in [('intents=64','intents=63'),('replies=5','replies=6'),('restore=0','restore=1'),
             ('request=1 handle','request=0 handle'),('steps=5','steps=6'),('done=10 clean=0','done=10 clean=1')]:
            with self.subTest(left=left),self.assertRaises(RuntimeError):parse(text.replace(left,right),fw,4)
        with self.assertRaises(RuntimeError):parse(text,fw,3)
