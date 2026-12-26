"""Replay 20F66's actual 802.11 event parser and wifid's RSSI conversion.

This runs small, pinned ARM64 code regions offline. CF objects and the link
are local test doubles. No kernel, radio, live network or user data involved.
"""
import hashlib,math,struct,subprocess,tempfile
from pathlib import Path
from functools import lru_cache
import camera_abi as abi
import hall_replay
from snapshot import ROOT,check
from store_recovery import write_json
from ios_images import digest

WIFID=Path('/Volumes/K20P1Build/build/sysimage/rootfs/usr/sbin/wifid')
DAEMON='08906514a5d1cb1009093aafa21f053c464ece32fb7b70fd8472b3ad74485531'
IO=abi.T/'symbolicated/System/Library/PrivateFrameworks/IO80211.framework/IO80211'
CF=abi.T/'symbolicated/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation'
CODE={
    '_Apple80211StartMonitoringEvent':(0x1d30dae08,0x1d30dae74,'bf9aae2ffe7cd5b9790ab21cbc7beb348147df68d133f8b24b5a556851f0633a'),
    '__eventRead':(0x1d30dfc48,0x1d30e0d3c,'9b908b9f536345c0c51d98dea1ed714acdac9d204d7359cb41c04c1ac2822e80'),
    '__dispatchlqmChangedEvent':(0x1d30e1120,0x1d30e195c,'72241de1f53d348c2b146757f8b4fd61c19f0b76958e08f87b3341cb981fa0b8')}
CF_STUB={0x1d58ef6b0:'_CFDictionaryCreateMutable',0x1d58ef68c:'_CFDictionaryAddValue',
         0x1d58ef728:'_CFNumberCreate',0x1d58ef758:'_CFRelease'}
# Only emulator scratch pages. Never used as physical device addresses.
HANDLE,PACKET,STATE,STACK,END=0x10000,0x12000,0x14000,0x18000,0x1c000
CALLBACK=0x10004b364
SCALE=0x10003ba88
HEADER=ROOT/'p1/src/p1-rssi.h'
DRIVER=ROOT/'p1/tests/link-rssi.c'

def read_macho(raw,addr,n):
    count=struct.unpack_from('<I',raw,16)[0];pos=32
    check(raw[:4]==b'\xcf\xfa\xed\xfe' and 0<count<256,'wrong Mach-O')
    for _ in range(count):
        cmd,length=struct.unpack_from('<II',raw,pos)
        check(8<=length<=len(raw)-pos,'bad load command')
        if cmd==0x19:
            v,vs,f,fs=struct.unpack_from('<4Q',raw,pos+24)
            if v<=addr and addr+n<=v+min(vs,fs) and f+fs<=len(raw):
                return raw[f+addr-v:f+addr-v+n]
        pos+=length
    raise RuntimeError('missing mapped bytes')

def daemon_key(raw,addr):
    pointer,n=struct.unpack('<QQ',read_macho(raw,addr+16,16))
    check(0<n<=32 and pointer>>32==0x200000,'unexpected string fixup')
    return read_macho(raw,0x100000000+(pointer&0xffffffff),n).decode('ascii')

@lru_cache(None)
def key(addr):
    p=abi.read('27.dylddata',addr+16,8,True)
    n=struct.unpack('<Q',abi.read('27.dylddata',addr+24,8))[0]
    check(0<n<=64,'bad event key')
    return abi.read('25',p,n).decode('ascii')

def verify_inputs():
    image=IO.read_bytes();daemon=WIFID.read_bytes()
    check(hashlib.sha256(daemon).hexdigest()==DAEMON,'different 20F66 wifid')
    syms=abi.symbol_table(IO);foundation=abi.symbol_table(CF)
    for name,(lo,hi,sha) in CODE.items():
        code=abi.read('25',lo,hi-lo)
        check(syms[name]==lo and read_macho(image,lo,hi-lo)==code and
              hashlib.sha256(code).hexdigest()==sha,'different IO80211 parser')
    for pc,name in CF_STUB.items():
        adrp,add,br=struct.unpack('<III',abi.read('26',pc,12))
        check(adrp&0x9f00001f==0x90000010 and add&0xffc003ff==0x91000210 and
              br==0xd61f0200,'unexpected CF branch island')
        pages=((adrp>>5)&0x7ffff)*4+((adrp>>29)&3)
        if pages&0x100000:pages-=0x200000
        target=(pc&~4095)+pages*4096+((add>>10)&4095)
        check(target==foundation[name],'CF function mismatch')
    # The callback and the RSSI handler are selected in the daemon itself.
    check(daemon_key(daemon,0x100215398)=='RSSI' and
          daemon_key(daemon,0x10021f3d8)=='SCALED_RSSI','different daemon keys')
    table=struct.unpack('<H',read_macho(daemon,0x100187fbc+(39-1)*2,2))[0]
    check(0x10004b400+4*table==0x10004b65c,'event 39 has different consumer')
    subscribe=struct.unpack('<3I',read_macho(daemon,0x100048534,12))
    check(subscribe[0]==0x528004e1 and subscribe[1]>>26==37 and
          0x100048538+(subscribe[1]&0x3ffffff)*4==0x10017123c and
          read_macho(daemon,0x10019d000+0xb95,80).split(b'\0')[0].endswith(
              b'monitoring APPLE80211_M_RSSI_CHANGED failed'),'subscription mismatch')
    return image,daemon

def vectors():
    with tempfile.TemporaryDirectory(prefix='wlan-rssi-') as t:
        exe=Path(t)/'rssi'
        subprocess.run(['clang','-std=c11','-O2','-Wall','-Werror','-Wextra',
            '-fsanitize=address,undefined','-fno-sanitize-recover=all',
            '-I',HEADER.parent,DRIVER,'-o',exe],check=True)
        data=subprocess.check_output([exe],timeout=10)
    check(len(data)==127*180,'missing vectors')
    return [data[i:i+180] for i in range(0,len(data),180)]

class Replay:
    def __init__(self,uc,image,daemon):
        from unicorn import arm64_const as reg
        self.r=reg
        self.u=u=uc.Uc(uc.UC_ARCH_ARM64,uc.UC_MODE_ARM)
        self.reg=[getattr(reg,'UC_ARM64_REG_X'+str(i)) for i in range(29)]
        rx=uc.UC_PROT_READ|uc.UC_PROT_EXEC
        rw=uc.UC_PROT_READ|uc.UC_PROT_WRITE
        for lo,n in [(0x1d30da000,4096),(0x1d30df000,0x3000),(0x1d30fd000,4096),
                     (0x1d58ef000,4096),(0x10004b000,4096),(0x100058000,8192),
                     (0x10003b000,4096),(0x100171000,4096)]:
            u.mem_map(lo,n,rx)
        for lo,hi,_ in CODE.values():u.mem_write(lo,read_macho(image,lo,hi-lo))
        wblocks=[(0x10004b3d4,0x10004b400),(0x10004b65c,0x10004b66c),
                 (0x100058f80,0x100059038),(SCALE,SCALE+60)]
        for lo,hi in wblocks:u.mem_write(lo,read_macho(daemon,lo,hi-lo))
        self.allowed=[(a,b) for a,b,_ in CODE.values()]+wblocks
        # Read-only jump table and runtime indirections for the selected code.
        for page in (0x100187000,0x100188000,0x1dadd8000,0x1dade8000):u.mem_map(page,4096,uc.UC_PROT_READ)
        u.mem_write(0x100187fbc,read_macho(daemon,0x100187fbc,78))
        for slot in (0x1dadd8c00,0x1dade87a0):u.mem_write(slot,struct.pack('<Q',HANDLE+0x700))
        u.mem_map(HANDLE,4096,rw);u.mem_map(STATE,8192,rw);u.mem_map(STACK,8192,rw)
        u.mem_map(PACKET,4096,uc.UC_PROT_READ)
        u.hook_add(uc.UC_HOOK_CODE,self.step)
        u.hook_add(uc.UC_HOOK_INTR,self.fault)
        self.initial=u.context_save()
    def fault(self,u,num,_):
        u.emu_stop()
        raise RuntimeError('unexpected guest exception')
    def step(self,u,pc,n,_):
        r=self.r
        get=lambda i:u.reg_read(self.reg[i])
        if pc==0x100059038:
            self.scaled=struct.unpack('<if',u.mem_read(STATE+0x108,8))
            u.emu_stop();return
        if pc==CALLBACK:
            check((get(0),get(1),get(2),get(3),get(4),get(5))==(0,HANDLE,39,0x500,8,STATE),
                  'unexpected callback ABI')
            self.called+=1
            # Stop at the framework boundary. Feed its actual dictionary
            # to the daemon's event switch below in a fresh guest context.
            u.emu_stop();return
        if pc==0x1d30fd410:
            size=get(2);check(size==16,'bad interface length')
            out=int(u.mem_read(get(0),size)!=u.mem_read(get(1),size))
        elif pc==0x1d58ef6b0:out=0x500
        elif pc==0x1d58ef728:
            check(get(1) in (3,9),'unexpected number type')
            out=0x800+len(self.numbers)
            self.numbers[out]=struct.unpack('<i',u.mem_read(get(2),4))[0]
        elif pc==0x1d58ef68c:
            name=key(get(1))
            check(get(0)==0x500 and name not in self.values and get(2) in self.numbers,'unexpected key/value')
            self.values[name]=self.numbers[get(2)];out=0
        elif pc==0x1001715c0:
            check(get(0)==0x500 and get(1)==0x100215398,'different daemon lookup')
            out=0x700 if 'RSSI' in self.values else 0
        elif pc==0x1001716c8:
            check(get(0)==0x700 and get(1)==3,'unexpected daemon RSSI conversion')
            u.mem_write(get(2),struct.pack('<i',self.values['RSSI']));out=1
        else:
            if any(lo<=pc<hi for lo,hi in self.allowed):return
            u.emu_stop()
            raise RuntimeError('unexpected guest call '+hex(pc))
        u.reg_write(self.reg[0],out)
        u.reg_write(r.UC_ARM64_REG_PC,u.reg_read(r.UC_ARM64_REG_LR))
    def execute(self,lo,args):
        r=self.r;u=self.u
        u.context_restore(self.initial)
        u.reg_write(r.UC_ARM64_REG_SP,STACK+8192)
        u.reg_write(r.UC_ARM64_REG_LR,END)
        for i,v in args.items():u.reg_write(self.reg[i],v)
        u.emu_start(lo,END,count=2000)
        check(u.reg_read(r.UC_ARM64_REG_PC) in (END,CALLBACK,0x100059038),'guest execution limit')
    def run(self,payload,subscribe=True,interface=b'en0'):
        self.numbers={};self.values={};self.called=0;self.scaled=None
        u=self.u
        u.mem_write(STATE,bytes(8192));u.mem_write(HANDLE,bytes(4096))
        u.mem_write(HANDLE+4,b'en0\0')
        u.mem_write(HANDLE+0x30,struct.pack('<Q',1))
        u.mem_write(HANDLE+0x40,struct.pack('<QQ',CALLBACK,STATE))
        if subscribe:
            self.execute(CODE['_Apple80211StartMonitoringEvent'][0],{0:HANDLE,1:39})
            check(u.reg_read(self.reg[0])==0,'subscription failed')
        packet=struct.pack('<6I16s',40+len(payload),1,6,1,1,39,interface)+payload
        u.mem_write(PACKET,bytes(4096));u.mem_write(PACKET,packet)
        self.execute(CODE['__eventRead'][0],{0:HANDLE,1:PACKET})
        if self.called and 'RSSI' in self.values:
            self.execute(0x10004b3d4,{25:39,22:STATE,21:0x500})
        return self.called,self.values.copy(),self.scaled

def audit():
    image,daemon=verify_inputs()
    uc=hall_replay.engine()
    replay=Replay(uc,image,daemon)
    cases=vectors();last=-1
    for i,data in enumerate(cases):
        count,fields,converted=replay.run(data)
        dbm=i-127
        check(count==1 and fields['RSSI']==dbm and fields['TXFRAMES']==19 and
              fields['RXFRAMES']==41 and not set(fields)&{'SNR','NOISE','CCA','PER_CORE_RSSI'},'event field mismatch')
        expect=.5+(dbm+77.5)/(2*math.sqrt((dbm+77.5)**2+450))
        check(converted and converted[0]==dbm and abs(converted[1]-expect)<1e-6 and
              last<converted[1]<1,'different signal mapping')
        last=converted[1]
    sample=cases[62]
    for n in (0,4,8,32,179):check(replay.run(sample[:n])==(0,{},None),'short event accepted')
    check(replay.run(sample,False)==(0,{},None) and replay.run(sample,True,b'en1')==(0,{},None),
          'unsubscribed or foreign interface')
    called,fields,value=replay.run(b'\0'+sample[1:])
    check(called==1 and 'RSSI' not in fields and value is None,'validity indicator ignored')
    report=dict(build='20F66',wifid_sha256=DAEMON,code_sha256={k:v[2] for k,v in CODE.items()},
        header_sha256=digest(HEADER),fixture_sha256=digest(DRIVER),emulator=uc.__version__,
        event=39,payload_min_bytes=180,valid_offset=0,dbm_s32_offset=4,tx_s32_offset=28,rx_s32_offset=36,
        synthetic_dbm_values=len(cases),unique_scaled_values=len(cases),short_rejected=[0,4,8,32,179],
        unsubscribed_rejected=True,other_interface_rejected=True,validity_clear_omits_rssi=True,
        sensor_or_network_access=False,device_tested=False,
        scope='Original subscription, event parser, daemon dispatch switch and conversion. CF calls emulated. No daemon state machine or UI.')
    write_json(ROOT/'evidence/p1/wifi-rssi-20F66.json',report)
    print('20F66 RSSI parser and daemon scale verified',len(cases),'synthetic levels, 8 negative controls')
    return report
if __name__=='__main__':audit()
