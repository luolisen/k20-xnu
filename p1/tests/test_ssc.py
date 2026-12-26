"""SSC wire framing and callback/ownership tests with an independent proto2 emitter."""
import struct,subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
def le(fmt,*xs):return struct.pack('<'+fmt,*xs)
def field(k,b):
    assert len(b)<128
    return bytes([8*k+2,len(b)])+b
def tlv(k,b):return le('BH',k,len(b))+b
def msg(flag,xid,kind,b):return le('BHHH',flag,xid,kind,len(b))+b
def uid(lo,hi):return le('BQBQ',9,lo,17,hi)
def u32(k,n):return le('BI',8*k+5,n)
def u64(k,n):return le('BQ',8*k+1,n)
SUID=uid(*([0xabababababababab]*2))
MAG=uid(123,456)
def control(tx,dest,ident,payload):
    nested=b'' if payload is None else field(2,payload)
    req=field(1,dest)+u32(2,ident)+field(3,bytes([8,1,16,0]))+field(4,nested)
    return msg(0,tx,32,tlv(1,le('H',len(req))+req)+tlv(16,b'\x01'))
def reply(tx,c=17):
    return msg(2,tx,32,tlv(2,le('HH',0,0))+tlv(16,le('Q',c)))
def indication(dest,bodies,c=17):
    content=field(1,dest)+b''.join(field(2,u32(1,n)+u64(2,t)+field(3,b)) for n,t,b in bodies)
    return msg(4,0,34,tlv(1,le('Q',c))+tlv(2,le('H',len(content))+content))
def hits(label,addresses):
    return indication(SUID,[(768,1,(field(1,label) if label else b'')+b''.join(field(2,u) for u in addresses))])
def vectors():
    return dict(ask=control(4,SUID,512,field(1,b'mag')+bytes([16,1,24,0])),
        enable=control(10,MAG,513,le('Bf',13,10.0)),disable=control(20,MAG,10,None),
        ok=reply(4),accepted=reply(10),ended=reply(20),wrong_txn=reply(31),wrong_client=reply(4,19),
        match=hits(b'mag',[MAG]),none=hits(b'mag',[]),unnamed=hits(None,[MAG]),several=hits(b'mag',[MAG,uid(987,654)]),
        crossed=hits(b'gyro',[MAG]),pseudo=hits(b'mag',[SUID]),missing=hits(b'mag',[u64(1,17)]),
        sample=indication(MAG,[(1025,100,field(1,le('fff',-1.125,0,23.25))),
            (1025,200,b''.join(le('Bf',13,x) for x in (0.5,-2,23.25)))]),
        nanval=indication(MAG,[(1025,300,field(1,le('fff',1,2,float('nan'))))]),
        duplicate=indication(MAG,[(1025,301,field(1,le('fff',1,2,3))),(1025,301,field(1,le('fff',4,5,6)))]))
class SSCTest(unittest.TestCase):
    def test_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);obj=d/'ssc'
            (d/'vectors.inc').write_text(''.join('static const uint8_t '+k+'[]={'+','.join(map(str,v))+'};\n' for k,v in vectors().items()))
            subprocess.run(['clang','-Wall','-Wextra','-Werror','-std=c11','-O1','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',P1/'src','-I',d,P1/'tests/ssc.c','-o',obj],check=True)
            self.assertEqual(subprocess.check_output([obj],text=True),'ssc port isolation, 3 commands, 2 samples, 65536 malformed inputs passed\n')
    def test_real_control_only(self):
        import sys
        sys.path.insert(0,str(P1/'scripts'))
        from slpi_device import PRIVATE,reads,sequences,parse,slpi
        d=PRIVATE/'runs/20261220T181925Z'
        raw,=sequences(reads(d,d))
        t=raw.decode('utf8','replace').replace('\r','')
        blob,_=slpi.verify();r=parse(t,blob,3)
        self.assertTrue(r['clean_link'] and r['ssc']['clean'])
        self.assertEqual(r['ssc']['control_acks'],7)
        self.assertEqual(r['ssc']['answered'],[])
        self.assertFalse(r['physical_sampling'])
        for before,after in (('P1ssc: peer=9','P1ssc: peer=10'),('P1ssc: slot=2','P1ssc: slot=3'),
             ('opened=7 closed=7','opened=7 closed=6'),('reports=0 named=0','reports=1 named=0'),
             ('P1suid: type=6','P1suid: type=5'),('in=17 out=15','in=10 out=1')):
            self.assertIn(before,t)
            with self.subTest(before=before),self.assertRaises(RuntimeError):parse(t.replace(before,after),blob,3)
        with self.assertRaises(RuntimeError):parse(t,blob,2)
    def test_kernel_trial_reference(self):
        import sys
        sys.path.insert(0,str(P1/'scripts'))
        from clean_kernel import trial_input
        from ios_images import digest
        folder,rec=trial_input('186')
        self.assertEqual(digest(folder/'kernel.macho'),rec['kernel_sha256'])
        for value in ('../186','0','0186','186/','20261220T181021Z'):
            with self.assertRaises(RuntimeError):trial_input(value)
