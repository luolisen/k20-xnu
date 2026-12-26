"""Map only P1 camera diagnostic arm64 PC/LR/FP records into the local 20F66 cache.
Use the actual executable section boundaries. Do not attribute an image to a
gap, app-private code, or data. Return addresses point past a 4-byte call.
"""
import argparse,bisect,functools,hashlib,json,re,struct,subprocess
from pathlib import Path
from camera_abi import T
from snapshot import check,PRIVATE,ROOT
from store_recovery import write_json
from ios_images import digest
import camera_cycles as cam

BASE=T/'symbolicated'
TRAP=re.compile(r'^P1mediaTrap: task=(mediaserverd|Camera|assetsd|MobileSlideShow) pid=(\d+) exception=(\d+) pc=([\da-f]+) lr=([\da-f]+) slide=([\da-f]+)$',re.M|re.I)
FRAME=re.compile(r'^P1mediaFrame: pid=(\d+) depth=(\d+) return=([\da-f]+)$',re.M|re.I)
def sections(path):
    with path.open('rb') as f:
        h=f.read(32)
        if len(h)!=32 or struct.unpack_from('<II',h)!=(0xfeedfacf,0x100000c):return
        count,size=struct.unpack_from('<2I',h,16)
        check(0<count<4096 and 0<size<=1<<23,'unexpected command area')
        cmds=f.read(size);i=0
        for _ in range(count):
            check(i+8<=len(cmds),'short load command')
            kind,n=struct.unpack_from('<2I',cmds,i)
            check(n>=8 and i+n<=len(cmds),'bad load command')
            if kind==0x19:
                check(n>=72,'short segment')
                ns=struct.unpack_from('<I',cmds,i+64)[0]
                check(72+ns*80==n,'wrong section count')
                for j in range(ns):
                    a=i+72+j*80
                    name,seg,start,length=struct.unpack_from('<16s16sQQ',cmds,a)
                    if length and name.rstrip(b'\0')==b'__text' and seg.rstrip(b'\0') in (b'__TEXT',b'__TEXT_EXEC'):
                        yield start,start+length
            i+=n
        check(i==size,'unparsed command bytes')

@functools.lru_cache(maxsize=1)
def catalog():
    rows=sorted((a,z,p) for p in BASE.rglob('*') if p.is_file() and not p.is_symlink() for a,z in sections(p))
    check(len(rows)>1000 and all(x[1]<=y[0] for x,y in zip(rows,rows[1:])),'incomplete or overlapping text ranges')
    return [r[0] for r in rows],rows
@functools.lru_cache(maxsize=50)
def symbols(p,a,z):
    raw=subprocess.check_output(['nm','-n',p],text=True,errors='replace',stderr=subprocess.DEVNULL)
    pairs=[]
    for row in raw.splitlines():
        fields=row.split(None,2)
        if len(fields)!=3 or fields[1] not in ('T','t') or not re.fullmatch('[a-fA-F0-9]{16}',fields[0]):continue
        addr=int(fields[0],16)
        if a<=addr<z:pairs.append((addr,fields[2]))
    pairs.sort()
    return [r[0] for r in pairs],pairs,digest(p)
def resolve(addr,slide,role):
    val=addr-slide-(0 if role=='pc' else 4)
    out=dict(role=role,mapped=False)
    if val<0x100000000 or val%4:return out
    starts,rows=catalog();i=bisect.bisect_right(starts,val)-1
    if i<0 or not rows[i][0]<=val<rows[i][1]:return out
    a,z,p=rows[i];addrs,syms,sha=symbols(p,a,z)
    out.update(image=p.name,cache_address=hex(val),image_sha256=sha)
    j=bisect.bisect_right(addrs,val)-1
    if j>=0:out.update(mapped=True,nearest_symbol=syms[j][1],offset=val-addrs[j])
    return out
def parts(text):
    marks=list(TRAP.finditer(text))
    for i,m in enumerate(marks):
        tail=text[m.end():marks[i+1].start() if i+1<len(marks) else len(text)]
        pid=int(m[2]);slide=int(m[6],16)
        addrs=[('pc',int(m[4],16)),('lr',int(m[5],16))]
        fp=list(FRAME.finditer(tail))
        check(len(fp)<=24 and all(int(x[1])==pid and int(x[2])==j for j,x in enumerate(fp)),
              'interleaved or incomplete frame sequence')
        addrs.extend(('return'+v[2],int(v[3],16)) for v in fp)
        yield dict(task=m[1],pid=pid,exception=int(m[3]),frames=[resolve(a,slide,r) for r,a in addrs])
def read(run):
    check(re.fullmatch(r'\d{8}T\d{6}Z',run),'invalid run')
    d=PRIVATE/'runs'/run
    check(d.resolve()==d and (d/'front-preview').is_file() and (d/'from-store.json').is_file(),'not a camera preview')
    files=sorted(d.glob('live-*.log'),key=lambda x:int(x.stem[5:]))
    check(files and all(x.resolve()==x and not x.stat().st_mode&0o077 for x in files),'missing or unsafe logs')
    return list(cam.sequences(files))
def final_messages(raw):
    # Kernel printf is not necessarily mirrored to the USB ring. Only
    # inspect XNU's own final message buffer, never splice it onto live data.
    separator=b'\n--- kernel message buffer ---\n'
    check(raw.count(separator)==1,'missing or repeated XNU message buffer')
    tail=raw.split(separator,1)[1].partition(b'\n--- panic buffer ---\n')[0]
    text=tail.decode(errors='replace').replace('\r','')
    prefix=r'^\[\s*(\d+)\.(\d{6})\]: (?=P1media(?:Trap|Frame):)'
    stamps=[int(m[1])*1000000+int(m[2]) for m in re.finditer(prefix+r'P1mediaTrap:',text,re.M)]
    normalized=re.sub(prefix,'',text,flags=re.M)
    check(len(stamps)==normalized.count('P1mediaTrap:')==len(TRAP.findall(normalized)) and
          normalized.count('P1mediaFrame:')==len(FRAME.findall(normalized)) and
          (not FRAME.search(normalized) or (TRAP.search(normalized) and TRAP.search(normalized).start()<FRAME.search(normalized).start())),
          'ambiguous kernel trap or incomplete report')
    return [dict(event,kernel_us=when) for event,when in zip(parts(normalized),stamps,strict=True)]
def reconcile(live,messages):
    # Two distinct occurrences of the same stack in a single source stay
    # distinct. Count a matching final/live pair only once.
    extra=list(live)
    for mark in messages:
        for i,x in enumerate(extra):
            if all(x[k]==mark[k] for k in ('task','pid','exception','frames')):
                extra.pop(i)
                break
    return messages+extra
def report(run):
    spans=read(run)
    live=[dict(event,span=i) for i,b in enumerate(spans) for event in parts(b.decode(errors='replace').replace('\r',''))]
    d=PRIVATE/'runs'/run
    final=d/'kernel.log'
    messages=[]
    if final.is_file():
        check(final.resolve()==final and not final.stat().st_mode&0o077 and (d/'interactive-returned').is_file(),'unsafe final log')
        messages=final_messages(final.read_bytes())
    unique=reconcile(live,messages)
    return dict(run=run,build='20F66',spans=[hashlib.sha256(b).hexdigest() for b in spans],
            kernel_log_sha256=digest(final) if final.is_file() else None,live_count=len(live),final_count=len(messages),traps=unique,
            limits=['Only mapped system __text is attributed. LR and FP returns are adjusted by one instruction.',
                    'A trap is recorded before exception delivery. Confirm process death separately in launchd.'])
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('run');ap.add_argument('--trial',type=int)
    a=ap.parse_args();r=report(a.run)
    if a.trial:
        e=json.loads((ROOT/f'evidence/p1/ios-{a.trial}.json').read_bytes())
        check(e['run']==a.run and e['manual_return_verified'],'mismatched session')
        write_json(ROOT/f'evidence/p1/camera-traps-{a.trial}.json',r)
    for t in r['traps']:
        print(t['task'],t['exception'])
        for x in t['frames']:print(x['role'],x.get('image'),x.get('nearest_symbol'),x.get('offset'))
    print('spans',len(r['spans']),'exceptions',len(r['traps']))
