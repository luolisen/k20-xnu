"""RAM-only HFSX interruption test. Frozen data never enters the clean generation chain."""
import json,os,re,secrets,struct,zlib
import lab_volume as lab,shadow_volume as sh,ram
from snapshot import check,ROOT,PRIVATE
from ios_images import digest
from store_layout import board_layout,BLK
from store_recovery import write_json

def path(run):
    check(re.fullmatch(r'\d{8}T\d{6}Z',run),'journal run')
    return lab.LAB/(run+'.cut')
def analyze(p):
    lab.validate_file(p)
    sectors=board_layout().sectors
    with p.open('rb') as f:
        idx=sh.indices(f,sectors)
        def page(k):
            check(k in idx,'missing journal page')
            f.seek(sh.SKIP+idx.index(k)*BLK)
            data=f.read(BLK);check(len(data)==BLK,'short read');return data
        h=page(0)[1024:1536];alt=page(sectors-1)[3072:3584]
        for vh in (h,alt):
            check(vh[:4]==b'HX\0\5' and struct.unpack_from('>II',vh,40)==(BLK,sectors) and
                  struct.unpack_from('>I',vh,4)[0]&0xe080==0x2000,'wrong HFSX geometry or flags')
        check(h[8:12]==b'HFSJ' and not struct.unpack_from('>I',h,4)[0]&256 and
              h[104:112]==alt[104:112] and h[12:16]==alt[12:16],'not a dirty HFSJ pair')
        k=struct.unpack_from('>I',h,12)[0];jib=page(k)
        off,n=struct.unpack_from('>QQ',jib,36)
        check(jib[:4]==b'\0\0\0\1' and n==32<<20 and off==(k+1)*BLK and off+n<sectors*BLK,'journal bounds')
        head=page(off//BLK)
        magic,endian,a,b,size,bl,checksum,jhs=struct.unpack_from('<IIQQQIII',head)
        c=0
        for x in head[:36]+bytes(4)+head[40:44]:c=((c<<8)^(c+x))&0xffffffff
        check(magic==0x4a4e4c78 and endian==0x12345678 and size==n and (c^0xffffffff)==checksum and
              a!=b and BLK<=a<=n and BLK<=b<=n and BLK<=bl<n and jhs==BLK and
              not (a|b|bl)%BLK,'journal not pending or header damaged')
        return dict(pages=len(idx),sector_count=sectors,dirty_hfsj=True,internal_bytes=n,
                    checksum_ok=True,start=a,end=b,pending_bytes=b-a if b>a else (n-a)+(b-BLK))
def verify(run):
    p=path(run);doc=p.with_suffix('.json')
    check(doc.resolve()==doc and doc.is_file() and doc.stat().st_uid==os.getuid() and not doc.stat().st_mode&0o077,'invalid interruption metadata')
    meta=json.loads(doc.read_text())
    check(meta['run']==run and meta['kind']=='snapshot' and meta['journal']==analyze(p) and digest(p)==meta['sha256'] and
          meta['parent']==digest(sh.verify(meta['generation']-1)) and meta['ram_only'],'invalid RAM snapshot')
    return p,meta

def prepare(dest,g,source=None):
    check(dest.parent==PRIVATE/'runs' and dest.resolve()==dest and g>=1,'unsafe interruption run')
    if source:
        p,meta=verify(source);check(meta['generation']==g,'snapshot generation mismatch')
    else:
        p=sh.verify(g);sh.materialize(p,board_layout())
    m=dest/'lab.map'
    m.write_bytes(lab.lab_map(p,shadow=True,cut=source)+secrets.token_hex(16).encode())
    write_json(dest/'lab.json',dict(generation=g,parent=digest(p),shadow=True,sectors=board_layout().sectors,
        cut=2 if source else 1,source=source))
    return m
def collect(serial,dest,raw):
    info=json.loads((dest/'lab.json').read_text());g=info['generation'];snapshot=info['cut']==1
    check(serial=='xnuloader' and dest.parent==PRIVATE/'runs' and dest.resolve()==dest and info['shadow'] and
          info['cut'] in (1,2) and not info['source']==dest.name,'wrong interruption route')
    key=(dest/'lab.map').read_bytes()[-32:].decode('ascii')
    check(re.fullmatch('[a-f0-9]{32}',key),'ticket')
    matches=re.findall(rb'P1 lab: returned HFSX bytes=(\d+) crc=([a-f0-9]+)\b',raw)
    check(len(matches)==1 and int(matches[0][0])==lab.SIZE and b'panic(cpu' not in raw and
          b'physical=0' in raw and (b'P1 lab: frozen journal, RAM only' in raw)==snapshot,'closure or export type')
    p=path(dest.name) if snapshot else lab.LAB/(dest.name+'.recovered')
    check(not p.exists() and not p.is_symlink(),'existing journal data')
    ram.fb(serial,'oem','p1data',key,timeout=12)
    ram.fb(serial,'get_staged',p,timeout=240);lab.validate_file(p)
    crc=0
    with p.open('rb') as f:
        while chunk:=f.read(4<<20):crc=zlib.crc32(chunk,crc)
        os.fsync(f.fileno())
    check(crc==int(matches[0][1],16),'export CRC')
    meta=dict(run=dest.name,kind='snapshot' if snapshot else 'replayed',ram_only=True,
              generation=g+1,source=info['source'],crc_ok=True,clean_checkpoint=False)
    if snapshot:
        check(info['parent']==digest(sh.verify(g)),'changed parent')
        meta['journal']=analyze(p)
    else:
        old,rec=verify(info['source'])
        text=b'\n'.join(f.read_bytes() for f in dest.glob('*.log'))
        j=rec['journal']
        facts=sh.materialize(p,board_layout())
        starts=set(re.findall(rb'p1hfs: replay begin from=(\d+) to=(\d+)',text))
        done=set(re.findall(rb'p1hfs: replay done entries=(\d+) bytes=(\d+) retries=(\d+) empty=(\d+)',text))
        check(info['parent']==digest(old) and starts=={(str(j['start']).encode(),str(j['end']).encode())} and
              len(done)==1,'missing or unexpected XNU journal range')
        entries,n,retries,empty=map(int,done.pop())
        check(entries>0 and n>0 and retries==0 and empty==1,'journal replay did not finish cleanly')
        meta.update(journal=j,xnu_replay_complete=True,fsck_pages=facts,fsck=True,
                    replay_entries=entries,replay_bytes=n,replay_retries=retries)
    write_json(p.with_suffix('.json'),dict(**meta,sha256=digest(p),parent=info['parent']))
    if snapshot:verify(dest.name)
    write_json(ROOT/f'evidence/p1/journal-{dest.name}.json',meta)
    ram.log('journal RAM experiment PASS',meta['kind'],meta['journal']['pending_bytes'],'pending bytes')
