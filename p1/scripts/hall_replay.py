"""Offline OEM position checks. Replay only pinned, pure AArch64 entry points.

No Android runtime, device handle, calibration write, or motor command. A zero
return from a single vendor function is NOT authority to move the actuator.
"""
import argparse,hashlib,itertools,json,re,struct,sys,zipfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
import hall_inputs as hall,lift_inputs as lift
from store_recovery import write_json
TOOL=hall.refs.P/'tools/hall-replay'
WHEEL='unicorn-2.1.4-cp37-abi3-macosx_11_0_arm64.whl'
HASH='d6c93e0f60328d8f4a1792af3f834137a28050fcc2305f2ec01efe8558a9844e'
OBJECTS={
    'libmivendor_module_calibration.so':(lift.CAL,0x5db0,(0x4fc0,0x51d4,0x53c8)),
    'mi.motor.daemon.so':(hall.FW['mi.motor.daemon.so'],0x9000,(0x7c58,0x7e6c,0x8060))}
NAMES=('bottom','top','position')
SIZES=(532,500,248)
# Guest addresses only. None represents a peripheral or device physical memory.
BASE,ARGS,STACK,END=0x100000,0x300000,0x400000,0x500000
def engine():
    wheel=TOOL/'wheels'/WHEEL
    check(digest(wheel)==HASH,'unverified emulator wheel')
    d=TOOL/'python'
    with zipfile.ZipFile(wheel) as z:
        for name in z.namelist():
            if name.startswith('unicorn/') and name.endswith(('.py','.dylib')):
                file=d/name
                check(file.resolve()==file and file.read_bytes()==z.read(name),'emulator drift')
    sys.path.insert(0,str(d))
    import unicorn as uc
    check(Path(uc.__file__).resolve()==d/'unicorn/__init__.py' and uc.__version__=='2.1.4','emulator version')
    return uc

def layout(name,data):
    sha,log,entries=OBJECTS[name]
    check(hashlib.sha256(data).hexdigest()==sha,'different motor module')
    p=struct.unpack_from('<16sHHIQQQIHHHHHH',data)
    check(p[0][:7]==b'\x7fELF\x02\x01\x01' and p[1:4]==(3,183,1) and
          p[9]==56 and p[11]==64,'not the expected arm64 Android shared object')
    sec=[struct.unpack_from('<IIQQQQIIQQ',data,p[6]+i*p[11]) for i in range(p[12])]
    dyn,=[q for q in sec if q[1]==11]
    st=sec[dyn[6]]
    syms={}
    for j in range(dyn[4],dyn[4]+dyn[5],dyn[-1]):
        pos,typ,_,_,addr,n=struct.unpack_from('<IBBHQQ',data,j)
        if typ&15==2:
            symbol=data[st[4]+pos:st[4]+st[5]].split(b'\0',1)[0].decode('ascii')
            syms[symbol]=(addr,n)
    for key,start,size in zip(NAMES,entries,SIZES):
        symbol='calibration_check_'+key+('_position' if key!='position' else '')
        check(syms.get(symbol)==(start,size),'changed calibration entry')
    segments=[]
    for i in range(p[10]):
        tag,flags,at,addr,_,fs,ms,align=struct.unpack_from('<IIQQQQQQ',data,p[5]+i*p[9])
        if tag!=1:continue
        check(flags in (4,5,6) and fs<=ms and at+fs<=len(data) and addr+ms<0x10000 and
              align==4096 and at%4096==addr%4096,'invalid load segment')
        segments.append((addr,ms,data[at:at+fs],flags==5))
    check(any(ex and addr<=min(entries) and log+4<=addr+len(b) for addr,_,b,ex in segments),
          'functions outside executable segment')
    return segments

class Replay:
    def __init__(self,uc,name,table):
        from unicorn import arm64_const as r
        self.r=r
        self.log=BASE+OBJECTS[name][1]
        self.func={k:(BASE+v,BASE+v+n) for k,v,n in zip(NAMES,OBJECTS[name][2],SIZES)}
        data=(hall.D/name).read_bytes()
        parts=layout(name,data)
        self.u=u=uc.Uc(uc.UC_ARCH_ARM64,uc.UC_MODE_ARM)
        for addr,n,content,ex in parts:
            at=BASE+(addr&~4095)
            size=(BASE+addr+n-at+4095)&~4095
            # ELF data is read-only too. The only writable guest pages are stack.
            u.mem_map(at,size,uc.UC_PROT_READ|(uc.UC_PROT_EXEC if ex else 0))
            u.mem_write(BASE+addr,content)
        check(len(table)==10 and all(len(x)==3 for x in table),'wrong calibration count')
        raw=b''.join(struct.pack('<4f',i,*q) for i,q in enumerate(table))
        u.mem_map(ARGS,4096,uc.UC_PROT_READ)
        u.mem_write(ARGS+256,raw)
        u.mem_map(STACK,4096,uc.UC_PROT_READ|uc.UC_PROT_WRITE)
        u.hook_add(uc.UC_HOOK_BLOCK,self.block)
        u.hook_add(uc.UC_HOOK_INTR,self.interrupt)
        self.calls=0
        self.clean=u.context_save()
    def block(self,u,addr,n,ctx):
        if addr==self.log:
            # __android_log_print is the only permitted external call.
            lr=u.reg_read(self.r.UC_ARM64_REG_LR)
            check(self.lo<lr<self.hi,'bad logging call site')
            self.logs+=1
            u.reg_write(self.r.UC_ARM64_REG_X0,0)
            u.reg_write(self.r.UC_ARM64_REG_PC,lr)
        elif not (self.lo<=addr and addr+n<=self.hi):
            u.emu_stop()
            raise RuntimeError('unexpected control flow outside position check')
    def interrupt(self,u,number,ctx):
        u.emu_stop()
        raise RuntimeError('unexpected guest exception')
    def run(self,kind,pos,sample,ref):
        r=self.r;u=self.u
        self.lo,self.hi=self.func[kind]
        u.context_restore(self.clean)
        u.mem_write(ARGS,struct.pack('<8f',pos,*sample,0,*ref))
        for reg,value in [(r.UC_ARM64_REG_SP,STACK+4096),(r.UC_ARM64_REG_LR,END),
                          (r.UC_ARM64_REG_X0,ARGS),(r.UC_ARM64_REG_X1,ARGS+16),(r.UC_ARM64_REG_X2,ARGS+256)]:
            u.reg_write(reg,value)
        self.logs=0
        u.emu_start(self.lo,END,count=300)
        check(u.reg_read(r.UC_ARM64_REG_PC)==END and u.reg_read(r.UC_ARM64_REG_SP)==STACK+4096,
              'unfinished calibration function')
        rc=u.reg_read(r.UC_ARM64_REG_W0)
        check(rc in (0,0xffffffff),'unexpected calibration return')
        self.calls+=1
        return (0 if not rc else -1,self.logs)

def expected(table,kind,pos,sample,ref):
    """Integer-sample model only. All differences are exactly representable in f32."""
    i=pos-(kind=='top')
    if not (0<=i<10):return (-1,2)
    if kind=='top':
        # In the daemon the argument 9 is decremented before indexing x2.
        x,y,z=(abs(a-b) for a,b in zip(table[i],sample))
        primary=x<3000 and y<6000 and z<3000 and sample[2]>0
        return (0 if y<6000 else -1,3 if primary else 4)
    x,y,z=(abs((q-o)-(s-r)) for q,o,s,r in zip(table[i],table[0],sample,ref))
    if kind=='position':return (0 if max(x,y,z)<510 else -1,0)
    check(kind=='bottom','unexpected check')
    primary=x<3000 and y<4500 and z<3000
    return (0 if y<4500 else -1,3 if primary else 4)

def fixtures():
    # Artificial inputs, including both sides of every strict comparison.
    table=[(100*i,-150*i,-4000+1000*i) for i in range(10)]
    for kind,pos,limits in [('bottom',0,(3000,4500,3000)),('top',9,(3000,6000,3000)),
                            ('position',5,(510,510,510))]:
        centre=table[pos-(kind=='top')]
        for delta in itertools.product(*[(0,v-1,v,v+1,1-v,-v,-v-1) for v in limits]):
            yield table,kind,pos,tuple(a+b for a,b in zip(centre,delta)),table[0]
        for idx in (-1,0,1,8,9,10,11):
            for z in (-32768,-1,0,1,32767):
                yield table,kind,idx,(-32768,0,z),(32767,0,1)
        for idx in range(1,10):
            ref=(11,23,-233)
            s=tuple(a-b+c for a,b,c in zip(table[idx],table[0],ref))
            yield table,kind,idx,s,ref

def samples(n):
    q=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
    proof=q['hall']
    check(q['run']=={36:lift.REST,53:'20261219T224937Z'}[n] and proof['restored'] and
          proof['completed'] and not proof['motor_command'] and not q['kernel_panic_in_received_log'],
          'unverified stationary trial')
    text=(PRIVATE/'runs'/q['run']/'kernel.log').read_bytes().decode('utf8','replace')
    if n==36:
        a=[tuple(map(int,x)) for x in re.findall(
            r'p1hall-private: index=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)',text)]
        check([x[0] for x in a]==list(range(8)) and [x[1] for x in a]==proof['stamps_ms']
              and proof['valid_sequence'] and proof['powerdown'],'changed reference observation')
    else:
        a=sorted(set(tuple(map(int,x)) for x in re.findall(
            r'p1field-private: i=(\d+) ms=(\d+) xyz=(-?\d+),(-?\d+),(-?\d+)',text)))
        check([x[0] for x in a]==list(range(128)) and proof['field']['complete']
              and proof['field']==lift.field_result(text),'changed field observation')
    check(all(any(x[2:]) and all(-32768<=v<=32767 for v in x[2:]) for x in a),'bad raw sample')
    return [x[2:] for x in a]

def audit():
    uc=engine()
    lift.provenance()
    table=list(struct.iter_unpack('<3h',lift.packet()[8:-4]))[:10]
    first,*other=fixtures()
    virtual=[Replay(uc,name,first[0]) for name in OBJECTS]
    actual=[Replay(uc,name,table) for name in OBJECTS]
    def compare(pair,t,kind,index,sample,ref):
        a,b=[v.run(kind,index,sample,ref) for v in pair]
        check(a==b==expected(t,kind,index,sample,ref),'vendor or model discrepancy')
        return a
    for test in [first,*other]:compare(virtual,*test)
    observations={}
    for n,points in [('factory',table),('36',samples(36)),('53',samples(53))]:
        matched=[]
        for s in points:
            b=compare(actual,table,'bottom',0,s,table[0])
            t=compare(actual,table,'top',9,s,table[0])
            normal=[compare(actual,table,'position',idx,s,table[0])[0]==0 for idx in range(10)]
            matched.append((b,t,normal,s[2]>=0))
        if n=='factory':
            check(all(z[2][idx] for idx,z in enumerate(matched)),'own table position did not match')
        observations[n]=dict(count=len(points),bottom=sum(b[0]==0 for b,t,a,p in matched),
            bottom_fallback_accepted=sum(b==(0,4) for b,t,a,p in matched),
            top=sum(t[0]==0 for b,t,a,p in matched),
            top_fallback_accepted=sum(t==(0,4) for b,t,a,p in matched),
            both_functions_pass=sum(t[0]==b[0]==0 for b,t,a,p in matched),
            top_after_daemon_sign_check=sum(p and t[0]==0 for b,t,a,p in matched),
            matches_position_zero=sum(a[0] for b,t,a,p in matched),
            unique_ordinary_match=sum(sum(a)==1 for b,t,a,p in matched))
    return dict(modules={m:v[0] for m,v in OBJECTS.items()},unicorn=uc.__version__,wheel_sha256=HASH,
        calls_per_binary=virtual[0].calls+actual[0].calls,boundary_cases=virtual[0].calls,
        agreement=True,observations=observations,log_stub_only=True,syscalls=False,
        top_table_index_for_position_9=8,daemon_sign_check='additional comparison after 0x5340 only',
        physical_endpoint_tested=False,motion_authorized_by_replay=False,calibration_changed=False,
        device_access=False)
if __name__=='__main__':
    report=audit()
    write_json(ROOT/'evidence/p1/hall-replay.json',report)
    print(json.dumps(report,indent=2))
