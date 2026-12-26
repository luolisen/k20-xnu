#!/usr/bin/env python3
"""Build a board DTB from this phone's Android images and validate the UEFI allocation map."""
from pathlib import Path
import hashlib, json, os, re, struct, subprocess, tempfile, tomllib
from snapshot import PRIVATE, check, adbtext, identity
P=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))
M=P/'src/helium/Mu-Silicium'
FDT=b'\xd0\x0d\xfe\xed'
def cells(b):
    return list(struct.unpack('>'+str(len(b)//4)+'I',b))
def ranges(b):
    check(len(b)>0 and len(b)%16==0,'bad 64-bit memory ranges')
    return [(a,a+l) for a,l in struct.iter_unpack('>QQ',b) if l>0]
def parse(blob):
    """Walk all tags, including FDT_NOP. Do not parse dtc's optional labels or formatting."""
    magic,total,off,strings,res,ver,compat,boot,ss,ns=struct.unpack_from('>10I',blob)
    check(magic==0xd00dfeed and ver==17 and total==len(blob) and off+ns<=total and strings+ss<=total,'FDT bounds')
    nodes={}; stack=[]
    def nul(start,end):
        z=blob.index(0,start,end)
        return blob[start:z].decode('ascii'),z+1
    while off<struct.unpack_from('>I',blob,8)[0]+ns:
        tag=struct.unpack_from('>I',blob,off)[0]; off+=4
        if tag==1:
            name,off=nul(off,len(blob)); off=(off+3)&~3
            stack.append(name)
            path='/'.join(stack) or '/'
            check(path not in nodes,'duplicate FDT node')
            nodes[path]={}
        elif tag==2: stack.pop()
        elif tag==3:
            n,idx=struct.unpack_from('>II',blob,off); off+=8
            key=nul(strings+idx,strings+ss)[0]; node=nodes['/'.join(stack) or '/']
            check(key not in node and off+n<=total,'invalid property')
            node[key]=blob[off:off+n]; off=(off+n+3)&~3
        elif tag==4: continue
        elif tag==9:
            check(not stack,'unclosed FDT node')
            return nodes
        else: raise ValueError(f'unknown FDT tag {tag}')
    raise ValueError('FDT missing END')
def put(f,node,name,value):
    subprocess.run(['fdtput','-t','bx',str(f),node,name,*[f'{c:x}' for c in value]],check=True)
def boot_trees(boot):
    check(boot[:8]==b'ANDROID!' and struct.unpack_from('<I',boot,40)[0] in (0,1,2),'unsupported boot header')
    length=struct.unpack_from('<I',boot,8)[0]; page=struct.unpack_from('<I',boot,36)[0]
    check(page==4096 and page+length<=len(boot),'kernel bounds')
    kernel=boot[page:page+length]
    pos=0; out=[]
    while (pos:=kernel.find(FDT,pos))>=0:
        n=int.from_bytes(kernel[pos+4:pos+8],'big')
        if n<40 or n>len(kernel)-pos or kernel[pos+20:pos+24]!=b'\0\0\0\x11':
            pos+=4; continue
        tree=kernel[pos:pos+n]; parse(tree)
        out.append(tree); pos+=n
    check(out and pos==-1 and kernel.endswith(out[-1]),'unrecognized appended DTB layout')
    return out
def overlay_trees(b):
    magic,size,hs,es,count,offset,page,version=struct.unpack_from('>8I',b)
    check((magic,hs,es,version)==(0xd7b7ab1e,32,32,0) and offset>=hs and offset+es*count<=size<=len(b),'DTBO bounds')
    trees=[]
    for i in range(count):
        n,loc=struct.unpack_from('>II',b,offset+i*es)
        check(loc>=offset+count*es and loc+n<=size,'DTBO outside table')
        tree=b[loc:loc+n]; parse(tree); trees.append(tree)
    return trees
def verify(live, board):
    check(live['/']['model']==b'RAPHAEL\0','expected RAPHAEL')
    cpus=sorted(n for n in live if n.startswith('/cpus/cpu@') and n.count('/')==2)
    check(len(cpus)==8,'expected 8 CPUs')
    for n,props in [('/',('model','compatible','qcom,board-id','qcom,msm-id')),('/memory',('reg',)),('/psci',('method',)),('/soc/interrupt-controller@17a00000',('reg',)),('/soc/timer',('interrupts','compatible')),('/reserved-memory/cont_splash_region',('reg',))]+[(c,('reg','device_type')) for c in cpus]:
        for key in props:
            check(live[n][key]==board[n][key],f'{n}/{key} differs from the live board')
    check(live['/psci']['method']==b'smc\0','PSCI method')
    check(cells(live['/']['qcom,msm-id'])==[339,0x20000] and cells(live['/']['qcom,board-id'])==[40,0],'SoC or board mismatch')
    check(cells(live['/soc/interrupt-controller@17a00000']['reg'])==[0x17a00000,0x10000,0x17a60000,0x100000],'GIC mismatch')
    ints=cells(live['/soc/timer']['interrupts'])
    check(ints[6]==1 and ints[7]+16==19,'unexpected timer PPI')
    banks=ranges(live['/memory']['reg'])
    reserved=[]
    for name,v in live.items():
        if name.startswith('/reserved-memory/') and 'reg' in v:
            reserved.extend((a,b,name) for a,b in ranges(v['reg']))
    check(len(reserved)>=1 and len(banks)>0,'missing RAM information')
    board_map=M/'Platforms/Xiaomi/raphaelPkg/Library/MemoryMapLib/MemoryMapLib.c'
    regions={}
    for line in board_map.read_text().splitlines():
        m=re.search(r'\{"([^"]+)",\s*(0x\w+),\s*(0x\w+),\s*AddMem,\s*(.*)\}',line)
        if not m: continue
        name,addr,length,flags=m.groups(); a=int(addr,16); b=a+int(length,16)
        check(name not in regions and a<b,'map duplicate/size')
        check(all(b<=x or a>=y for x,y in regions.values()),f'overlapping region {name}')
        regions[name]=(a,b)
        if re.search(r'\b(Conv|BsData|BsCode)\b',flags) or name=='XNU Payload':
            check(any(x<=a<b<=y for x,y in banks),f'{name} outside RAM')
            for x,y,owner in reserved: check(b<=x or a>=y,f'{name} hits {owner}')
    check(regions['Display Reserved']==ranges(live['/reserved-memory/cont_splash_region']['reg'])[0],'display map')
    fd=tomllib.loads((M/'Resources/Configs/raphael.toml').read_text())['uefi_fd']
    check(regions['UEFI FD']==(fd['base'],fd['base']+fd['size']),'FD map')
    loader=(P/'src/raphael/xnuloader/loader.c').read_text()
    for key,value in zip(('PAYLOAD_BASE','PAYLOAD_MAX_SIZE'),(regions['XNU Payload'][0],regions['XNU Payload'][1]-regions['XNU Payload'][0])):
        check(int(re.search(r'#define\s+'+key+r'\s+(0x[0-9a-fA-F]+)',loader)[1],16)==value,key+' mismatch')
    check(not any(n in board for n in ('/__fixups__','/__local_fixups__')),'unresolved overlay')
    check(not {'rng-seed','kaslr-seed','linux,initrd-start','linux,initrd-end'}&set(board.get('/chosen',{})),'runtime boot state present')
    return dict(cpus=len(cpus),timer_ppi=ints[7]+16,ram_banks=banks,display=regions['Display Reserved'],uefi_regions=len(regions),reservations=len(reserved),fd=regions['UEFI FD'],payload=regions['XNU Payload'])
def main():
    os.umask(0o077)
    private=PRIVATE/'pre-p1'
    doc=json.loads((private/'snapshot.json').read_text())
    def raw(name):
        b=(private/name).read_bytes()
        check(hashlib.sha256(b).hexdigest()==doc['files'][name]['sha256'],f'{name} changed')
        return b
    live=parse(raw('live.dtb'))
    provenance=private/'dt-indices.json'
    if not provenance.exists():
        check(identity()==(private/'.target').read_text(),'target changed')
        ids=[int(adbtext('getprop ro.boot.'+n+'_idx')) for n in ('dtb','dtbo')]
        provenance.write_text(json.dumps(ids))
    idx,oid=json.loads(provenance.read_text())
    bases=boot_trees(raw('boot.img')); overlays=overlay_trees(raw('dtbo.img'))
    check(0<=idx<len(bases) and 0<=oid<len(overlays),'invalid boot selection')
    base,overlay=bases[idx],overlays[oid]
    out=P/'out/board'; out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out) as d:
        tmp=Path(d); a,b,f=tmp/'base',tmp/'overlay',tmp/'result'
        a.write_bytes(base); b.write_bytes(overlay)
        subprocess.run(['fdtoverlay','-i',str(a),'-o',str(f),str(b)],check=True)
        fields=parse(overlay)['/']
        check(set(fields)=={'model','compatible','qcom,board-id'},'unexpected Android overlay root metadata')
        for name,value in fields.items(): put(f,'/',name,value)
        put(f,'/memory','reg',live['/memory']['reg'])
        summary=verify(live,parse(f.read_bytes()))
        summary.update(base_count=len(bases),base_index=idx,overlay_count=len(overlays),overlay_index=oid,sha256=hashlib.sha256(f.read_bytes()).hexdigest())
        f.replace(out/'raphael.dtb')
    (out/'board.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)
if __name__=='__main__': main()
