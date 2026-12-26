"""A full-geometry HFSX disk, sparse in RAM. Android only hosts a read-only
carrier file. A clean USB return must pass an independent host fsck before
the next run can load the result.
"""
import hashlib,json,os,re,secrets,struct,subprocess,tempfile,zlib
from pathlib import Path
import lab_volume as lab
from store_layout import STORE,private,board_layout,fsck,transfer,ranges,ordinary,BLK,MIB
from snapshot import PRIVATE,check
from ios_images import digest
import ram
HEADER=struct.Struct('<8sIIQII')
SKIP=MIB
LIMIT=(lab.SIZE-SKIP)//BLK
def path(g):
    check(type(g)==int and 0<=g<100000,'shadow generation')
    return lab.LAB/('shadow-%05d.pack'%g)
def indices(src,sectors):
    head=src.read(SKIP);check(len(head)==SKIP,'sparse index size')
    magic,ver,count,size,a,b=HEADER.unpack_from(head)
    check(magic==b'K20SHD01' and ver==1 and 1<=count<=LIMIT and sectors==size and not (a or b),'sparse header')
    rows=struct.unpack_from('<%dI'%count,head,HEADER.size)
    check(0 in rows and sectors-1 in rows and max(rows)<sectors and len(set(rows))==count and
          not any(head[HEADER.size+4*count:]),'invalid sparse index or incomplete boundaries')
    return rows
def materialize(p,layout,*,inline_run=None):
    if inline_run is None:lab.validate_file(p)
    else:
        check(inline_run.parent==PRIVATE/'runs' and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',inline_run.name) and
              inline_run.resolve()==inline_run and inline_run.stat().st_uid==os.getuid() and
              not inline_run.stat().st_mode&0o077 and p==inline_run/'inline.pack' and p.resolve()==p and
              p.is_file() and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077 and
              p.stat().st_nlink==1 and p.stat().st_size==lab.SIZE,'unsafe RAM candidate result')
    with tempfile.NamedTemporaryFile(dir=STORE,prefix='shadow-check-',suffix='.hfsx') as disk,p.open('rb') as src:
        dst=Path(disk.name);disk.truncate(layout.data_length)
        rows=indices(src,layout.sectors)
        # Coalesce adjacent packed rows while keeping an independent logical ordering.
        start=0
        while start<len(rows):
            end=start+1
            while end<len(rows) and end<start+1024 and rows[end]==rows[end-1]+1:end+=1
            n=(end-start)*BLK;d=src.read(n)
            check(len(d)==n,'short sparse input')
            disk.seek(rows[start]*BLK);check(disk.write(d)==n,'short HFSX reconstruction')
            start=end
        while data:=src.read(4*MIB):check(data==bytes(len(data)),'unexpected data in free pages')
        disk.flush();os.fsync(disk.fileno())
        fsck(dst,layout)
        dst.with_name(dst.name+'.fsck').unlink()
        return len(rows)
def record(p,g,prior):
    check(p==path(g) and (g==0)==(prior is None),'shadow parent')
    layout=board_layout()
    count=materialize(p,layout)
    rec=dict(generation=g,sha256=digest(p),parent=prior,sectors=layout.sectors,pages=count,fsck=True)
    with p.with_suffix('.json').open('x') as f:json.dump(rec,f,indent=2);f.flush();os.fsync(f.fileno())
    return rec
def seed():
    private()
    d=path(0)
    if d.exists():return verify(0)
    layout=board_layout();src=STORE/'empty.hfsx'
    ordinary(src,layout.data_length)
    meta=json.loads((STORE/'seed.json').read_text())
    spans=ranges(src)
    check(meta['replayed_fsck'] and spans==list(map(tuple,meta['ranges'])) and meta['sha256']==transfer(src,spans),'stale HFSX seed')
    pages=[];zero=bytes(BLK)
    with d.open('xb') as out,src.open('rb') as f:
        out.truncate(lab.SIZE);out.seek(SKIP)
        for off,n in spans:
            f.seek(off)
            for k in range(off//BLK,(off+n)//BLK):
                b=f.read(BLK);check(len(b)==BLK,'short seed')
                if b!=zero:
                    check(len(pages)<LIMIT,'too many seed pages')
                    pages.append(k);out.write(b)
        out.seek(0);out.write(HEADER.pack(b'K20SHD01',1,len(pages),layout.sectors,0,0))
        out.write(struct.pack('<%dI'%len(pages),*pages))
        out.flush();os.fsync(out.fileno())
    r=record(d,0,None)
    ram.log('sparse seed PASS pages',r['pages'],'logical sectors',layout.sectors)
    return d
def verify(g):
    private();p=path(g)
    lab.validate_file(p)
    doc=p.with_suffix('.json')
    check(doc.is_file() and not doc.is_symlink() and doc.stat().st_uid==os.getuid() and not doc.stat().st_mode&0o077,'metadata path')
    rec=json.loads(doc.read_text())
    check(rec['generation']==g and rec['fsck'] and rec['sha256']==digest(p) and rec['sectors']==board_layout().sectors,'shadow changed')
    if g:
        check(rec['parent']==json.loads(path(g-1).with_suffix('.json').read_text())['sha256'],'parent changed')
    return p
def open_for_analysis(g):
    """Host-side evidence only. The boot path always requires a live verified file."""
    private();p=path(g)
    if os.path.lexists(p):return verify(g).open('rb')
    import history_data
    history_data.secured(p.with_suffix('.json'))
    record=json.loads(p.with_suffix('.json').read_bytes())
    check(g>0 and record['generation']==g and record['fsck'] and
          record['sectors']==board_layout().sectors and
          record['parent']==json.loads(path(g-1).with_suffix('.json').read_bytes())['sha256'],
          'checkpoint provenance changed')
    return history_data.archived_lab_reader(p,record['sha256'],lab.SIZE)

def prepare(dest,g):
    p=verify(g)
    check(dest.parent==PRIVATE/'runs' and dest.resolve()==dest and not path(g+1).exists() and not path(g+1).with_suffix('.json').exists(),'shadow path')
    count=materialize(p,board_layout())
    ram.log('full HFSX host fsck passed generation',g,'packed pages',count)
    m=dest/'lab.map'
    m.write_bytes(lab.lab_map(p,shadow=True)+secrets.token_hex(16).encode('ascii'))
    (dest/'lab.json').write_text(json.dumps(dict(generation=g,parent=digest(p),shadow=True,sectors=board_layout().sectors)))
    return m
def collect(serial,dest,raw):
    private()
    info=json.loads((dest/'lab.json').read_text())
    check(serial=='xnuloader' and dest.parent==PRIVATE/'runs' and dest.resolve()==dest and info.get('shadow'),'invalid run')
    key=(dest/'lab.map').read_bytes()[-32:].decode('ascii')
    check(re.fullmatch('[a-f0-9]{32}',key),'ticket')
    g=info['generation'];dst=path(g+1);temp=lab.LAB/(dest.name+'.shadow')
    matches=re.findall(rb'P1 lab: returned HFSX bytes=(\d+) crc=([a-f0-9]+)\b',raw)
    check(len(matches)==1 and int(matches[0][0])==lab.SIZE and b'panic(cpu' not in raw,'no clean sparse return')
    check(not dst.exists() and not temp.exists() and not temp.is_symlink(),'shadow output collision')
    ram.fb(serial,'oem','p1data',key,timeout=12)
    ram.fb(serial,'get_staged',temp,timeout=240)
    lab.validate_file(temp);crc=0
    with temp.open('rb') as f:
        while block:=f.read(4*MIB):crc=zlib.crc32(block,crc)
        os.fsync(f.fileno())
    check(crc==int(matches[0][1],16) and digest(verify(g))==info['parent']!=digest(temp),'sparse USB checksum or lineage')
    count=materialize(temp,board_layout())
    temp.rename(dst);rec=record(dst,g+1,info['parent']);verify(g+1)
    check(count==rec['pages'],'sparse verification disagreement')
    (dest/'lab-received').write_text(str(g+1)+'\n')
    ram.log('HFSX readback PASS generation',g+1,'logical sectors',rec['sectors'],'pages',count,'CRC and fsck OK')
if __name__=='__main__':seed()
