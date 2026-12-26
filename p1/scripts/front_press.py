"""Reproduce the AKM09970 press branch from this unit's OEM daemon offline.
Only the arithmetic leading to the branch is executed. No callbacks or I/O.
"""
import hashlib,itertools,json,os,re,struct,subprocess,tempfile,zlib
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
import hall_replay as h,hall_inputs as hall,front_survey as survey,front_travel as travel
import front_device as fd,camera_cycles as cam
from store_recovery import write_json
NAME='raphael-press.bin'
DAEMON='mi.motor.daemon.so'
def packet(table=None):
    if table is None:table=hall.config()
    old=survey.packet()
    raw=b''.join(struct.pack('<3h',*row) for row in table)
    check(len(table)==11 and len(raw)==66 and raw[:60]==old[8:68] and raw[60:]!=old[68:74] and
          table[10]!=table[9],'unbound or ambiguous trigger')
    data=b'RPPRES01'+raw
    return data+struct.pack('<I',zlib.crc32(data))

class Press:
    def __init__(self,uc,rows):
        from unicorn import arm64_const as r
        self.u=u=uc.Uc(uc.UC_ARCH_ARM64,uc.UC_MODE_ARM)
        self.base=h.BASE;self.sp=h.STACK;self.r=r
        elf=(hall.D/DAEMON).read_bytes()
        spans=h.layout(DAEMON,elf)
        for a,n,data,x in spans:
            if not x:continue
            check(a<=0x4d84 and a+len(data)>0x59c0,'missing daemon routine')
            at=h.BASE+(a&~4095)
            u.mem_map(at,(h.BASE+a+n-at+4095)&~4095,uc.UC_PROT_READ|uc.UC_PROT_EXEC)
            u.mem_write(h.BASE+a,data)
        u.mem_map(h.STACK,4096,uc.UC_PROT_READ);u.mem_map(h.ARGS,4096,uc.UC_PROT_READ)
        # SP+140 contains ten (position, x, y, z) tuples. SP+130 holds
        # the trigger tuple. S8 and the two spill slots hold position 9.
        u.mem_write(h.STACK+0x140,b''.join(struct.pack('<4f',i,*v) for i,v in enumerate(rows[:10])))
        u.mem_write(h.STACK+0x134,struct.pack('<3f',*rows[10]))
        u.mem_write(h.STACK+0x50,struct.pack('<2f',rows[9][1],rows[9][0]))
        u.reg_write(r.UC_ARM64_REG_SP,h.STACK)
        u.reg_write(r.UC_ARM64_REG_S8,struct.unpack('<I',struct.pack('<f',rows[9][2]))[0])
        u.reg_write(r.UC_ARM64_REG_X25,0x407f400000000000)
        u.reg_write(r.UC_ARM64_REG_X28,h.ARGS)
        u.hook_add(uc.UC_HOOK_CODE,self.step)
        self.clean=u.context_save()
    def step(self,u,addr,n,ctx):
        pc=addr-self.base
        if pc in (0x5734,0x5998):
            u.emu_stop();return
        if not (0x58e4<=pc<0x5998 and n==4):
            u.emu_stop()
            raise RuntimeError('unexpected control flow outside press comparison')
    def run(self,xyz,armed):
        u=self.u;u.context_restore(self.clean)
        u.mem_write(h.STACK+0xf4,struct.pack('<3h',*xyz))
        u.mem_write(h.ARGS+0x720,bytes([int(armed)]))
        u.emu_start(h.BASE+0x58e4,h.BASE+0x599c,count=64)
        result=u.reg_read(self.r.UC_ARM64_REG_PC)-h.BASE
        check(result in (0x5734,0x5998),'unfinished or unexpected press branch')
        return result==0x5998

def observed(n):
    path=ROOT/f'evidence/p1/front-interactive-{n}.json'
    interactive=path.is_file()
    if not interactive:path=ROOT/f'evidence/p1/front-preview-{n}.json'
    doc=json.loads(path.read_bytes())
    folder=PRIVATE/'observations'/str(n)/'log'
    if not folder.exists():folder=PRIVATE/'runs'/doc['run']
    run=PRIVATE/'runs'/doc['run']
    if interactive:
        files=sorted(folder.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
        check(files and all(f.is_file() and f.resolve()==f and not f.stat().st_mode&0o077 and
             (not (run/f.name).exists() or (run/f.name).samefile(f)) for f in files) and
             all((run/f.name).samefile(f) for f in (files[0],files[-1])),'invalid interactive source')
    else:files=fd.raw_files(run)
    check(len(files)==doc['reads'],'unexpected log count for '+str(n))
    spans=list(cam.sequences(files))
    check([hashlib.sha256(x).hexdigest() for x in spans]==doc['span_sha256'],'altered logs for '+str(n))
    seen={}
    for part in spans:
        t=part.decode('utf8','replace').replace('\r','')
        marks=list(fd.MOTOR.finditer(t))
        for i,m in enumerate(marks):
            section=t[m.end():marks[i+1].start() if i+1<len(marks) else len(t)]
            key=int(m[1]),int(m[2])
            samples=travel.receive(travel.SAMPLE,section);rest=travel.receive(travel.GROUP,section)
            if not samples or not rest:continue
            check(key not in seen or seen[key]==(samples,rest),'different overlapping trace')
            seen[key]=samples,rest
    for key,(samples,rest) in sorted(seen.items()):
        for v in rest:yield ('raised' if v[0] in (1,2) else 'bottom_check'),v[2:],None
        for v in samples:yield ('down' if v[0] else 'up'),v[3:6],v[6]
def run(trials=(147,149,150,151,152)):
    rows=hall.config()
    model=Press(h.engine(),rows)
    top,trigger=rows[9:];limits=[abs(a-b)+c for a,b,c in zip(top,trigger,(200,500,500))]
    results=[];hits=0
    def verify(v,armed):
        nonlocal hits
        delta=[abs(x-y) for x,y in zip(v,top)]
        expected=armed and delta[0]<limits[0] and delta[1]<limits[1] and delta[2]>limits[2]
        firmware=model.run(v,armed)
        check(expected==firmware,'firmware press branch differs')
        results.append(struct.pack('<5h',*v,armed,firmware));hits+=firmware
        return firmware
    def axis(base,lim):
        return sorted({a for a in (base,-32768,32767,base-lim,base-lim-1,base-lim+1,base+lim,base+lim-1,base+lim+1)
                        if -32768<=a<=32767})
    for v in itertools.product(*(axis(a,b) for a,b in zip(top,limits))):
        for k in (True,False):verify(v,k)
    synthetic=len(results);stats={}
    for n in trials:
        table={};q=[]
        for kind,v,pos in observed(n):
            armed=verify(v,True);check(not verify(v,False),'disarmed press')
            counts=table.setdefault(kind,dict(samples=0,if_armed=0));counts['samples']+=1;counts['if_armed']+=int(armed)
            if pos is not None and armed:q.append(pos)
        check(table['raised']['samples'] and not table['raised']['if_armed'] and q,'unexpected raised trace or trajectory')
        stats[str(n)]=dict(groups=table,moving_matches_q10=[min(q),max(q)])
    raw=survey.packet()+packet(rows)+b''.join(results)
    with tempfile.TemporaryDirectory() as tmp:
        exe=Path(tmp)/'test'
        subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O2','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all',ROOT/'p1/tests/front_press.c','-o',exe],check=True)
        a=subprocess.check_output([exe],input=raw).decode()
        check(a==f'matched={len(results)} hits={hits}\n','C decisions differ')
    return dict(firmware_sha256=hall.FW[DAEMON],code='data_process_func 0x58e4..0x5998',
        source='This phone, factory row 9 and separate trigger row. No production calibration modified.',
        callback=15,cases=len(results),artificial_boundary_cases=synthetic,armed_hits=hits,
        all_c_vs_arm64_verified=True,unarmed_hits=0,observed=stats,physical_press_tested=False,
        limits=['All prior motion was normal or a monitored stop. No intentional pressure.',
                'Only arm with confirmed top and gates off. Disarm before motion.'])
if __name__=='__main__':
    os.umask(0o077);r=run();write_json(ROOT/'evidence/p1/front-press-replay.json',r)
    print('OEM vs C',r['cases'],'boundaries',r['artificial_boundary_cases'],'matches',r['armed_hits'])
    for n,v in r['observed'].items():print(n,v['groups']['raised'],v['moving_matches_q10'])
