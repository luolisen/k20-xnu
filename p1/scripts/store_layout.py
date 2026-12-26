"""Local store geometry. Calculations are relative to the validated userdata GPT entry.

No phone I/O in this module. Ordinary files under FileVault only. Never format
a physical disk. The device returned by attachment must be a whole, virtual
raw image whose exact backing path and capacity match our new file.
"""
import contextlib,errno,hashlib,json,os,re,shutil,struct,subprocess,tempfile
from dataclasses import dataclass
from pathlib import Path
from snapshot import PRIVATE,ROOT,check
from lab_volume import ensure_private,plist
from local_cache import bind_geometry
from ram import log
from ios_images import digest
BLK=4096
MIB=1<<20
GIB=1<<30
SLOT=4*GIB
PREFIX=8*MIB
DATA=2*SLOT
TAIL=16*MIB
STORE=PRIVATE/'store'
@dataclass(frozen=True)
class Layout:
    size:int
    @property
    def data_length(self):return (self.size-TAIL-DATA)//MIB*MIB
    @property
    def sectors(self):return self.data_length//BLK
    def system(self,slot,n):
        check(type(slot)==int and slot in (0,1) and type(n)==int and 0<n<=SLOT-PREFIX and not n%BLK,'invalid slot or APFS length')
        return slot*SLOT+PREFIX,n
    def regions(self):
        return {'records':(0,2*BLK),'system_a':self.system(0,SLOT-PREFIX),'system_b':self.system(1,SLOT-PREFIX),
                'var':(DATA,self.data_length),'reserved_end':(DATA+self.data_length,self.size-DATA-self.data_length)}
    def __post_init__(self):
        check(type(self.size)==int and self.size%BLK==0 and 8*GIB<=self.data_length and self.sectors<1<<32,'invalid container size')
        last=0
        for off,n in self.regions().values():
            check(off>=last and n>0 and (off|n)%BLK==0 and n<=self.size-off,'layout overlap')
            last=off+n
        check(last==self.size and TAIL<=self.size-DATA-self.data_length<TAIL+MIB,'tail length')
def board_layout():
    a,b,*_=bind_geometry()
    return Layout((b-a+1)*BLK)
def private():
    ensure_private()
    STORE.mkdir(mode=0o700,exist_ok=True)
    check(STORE.resolve()==STORE and STORE.stat().st_uid==os.getuid() and not STORE.stat().st_mode&0o077,'store directory')
def ordinary(p,size):
    check(p.parent==STORE and p.resolve()==p and p.is_file() and p.stat().st_nlink==1 and
          p.stat().st_uid==os.getuid() and p.stat().st_size==size and not p.stat().st_mode&0o077,'unsafe disk image')
@contextlib.contextmanager
def attached(p,layout,write=False):
    size=layout.data_length
    ordinary(p,size)
    if write:
        check(p.name=='empty.new' and p.stat().st_blocks==0,'only new sparse files may be formatted')
    check(all(im.get('image-path')!=str(p) for im in plist('hdiutil','info','-plist')['images']),'already attached')
    args=[] if write else ['-readonly']
    res=plist('hdiutil','attach','-nomount','-noverify','-noautofsck',*args,'-imagekey','diskimage-class=CRawDiskImage',str(p),'-plist')
    disk,=[item['dev-entry'] for item in res['system-entities'] if 'dev-entry' in item]
    check(re.fullmatch('/dev/disk[0-9]+',disk),'disk image path')
    try:
        im,=[v for v in plist('hdiutil','info','-plist')['images'] if v.get('image-path')==str(p)]
        check([x.get('dev-entry') for x in im['system-entities']]==[disk],'unexpected image partitions')
        d=plist('diskutil','info','-plist',disk)
        check(d['WholeDisk'] and d['TotalSize']==size and d['VirtualOrPhysical']=='Virtual' and
              d['BusProtocol']=='Disk Image' and d['WritableMedia']==write and not d.get('MountPoint') and
              not d['Internal'] and d['DeviceNode']==disk,'refusing non-image target')
        ordinary(p,size)
        yield disk.replace('/dev/disk','/dev/rdisk')
    finally:
        subprocess.run(['hdiutil','detach',disk],check=True,capture_output=True,timeout=90)
def fsck(p,layout):
    ordinary(p,layout.data_length)
    with p.open('rb') as f:
        for pos in (1024,layout.data_length-1024):
            f.seek(pos);h=f.read(512)
            check(h[:4]==b'HX\0\5' and struct.unpack_from('>II',h,40)==(BLK,layout.sectors),'HFSX volume header')
            if pos==1024:
                check(struct.unpack_from('>I',h,4)[0]&0xe100==0x2100,'unclean volume or journal')
    with attached(p,layout) as dev:
        proc=subprocess.run(['/sbin/fsck_hfs','-fn',dev],capture_output=True,timeout=600)
    raw=proc.stdout+proc.stderr
    (STORE/(p.name+'.fsck')).write_bytes(raw)
    check(proc.returncode==0 and all(x in raw for x in (b'appears to be OK',b'Checking catalog file',b'Checking volume bitmap')),'HFSX check failed')
def ranges(p):
    size=p.stat().st_size
    pos=0;spans=[]
    with p.open('rb') as f:
        while pos<size:
            try:lo=os.lseek(f.fileno(),pos,os.SEEK_DATA)
            except OSError as e:
                if e.errno!=errno.ENXIO:raise
                break
            hi=min(size,os.lseek(f.fileno(),lo,os.SEEK_HOLE))
            check(pos<=lo<hi<=size and not (lo|hi)%BLK,'sparse extent geometry')
            if spans and sum(spans[-1])==lo:spans[-1]=(spans[-1][0],hi-spans[-1][0])
            else:spans.append((lo,hi-lo))
            pos=hi
    check(spans and spans[0][0]==0 and sum(spans[-1])==size,'missing headers')
    return spans
def transfer(src,spans,target=None,base=0):
    h=hashlib.sha256()
    with src.open('rb') as f:
        for pos,n in spans:
            f.seek(pos)
            if target is not None:target.seek(base+pos)
            while n:
                part=f.read(min(n,4*MIB));check(part,'short sparse extent')
                if target is not None:check(target.write(part)==len(part),'short write')
                h.update(part);n-=len(part)
    return h.hexdigest()
def seed():
    private()
    layout=board_layout()
    p=STORE/'empty.hfsx'
    new=STORE/'empty.new'
    check(shutil.disk_usage(STORE).free>24*GIB,'need scratch space')
    if not p.exists():
        with new.open('xb') as f:f.truncate(layout.data_length);f.flush();os.fsync(f.fileno())
        log('formatting sparse FileVault image only, MiB',layout.data_length//MIB)
        with attached(new,layout,True) as dev:
            subprocess.run(['/sbin/newfs_hfs','-s','-J','32m','-U','0','-G','0','-M','0755','-b','4096','-v','K20Data',dev],check=True,timeout=420)
        fsck(new,layout)
        new.rename(p)
        p.chmod(0o400)
    fsck(p,layout)
    spans=ranges(p);used=sum(x[1] for x in spans)
    check(used<3*GIB,'unexpectedly dense seed')
    log('sparse seed extents',len(spans),'initialized bytes',used)
    check(used>0 and p.stat().st_blocks*512<=3*GIB,'sparse allocation')
    with tempfile.NamedTemporaryFile(mode='w+b',dir=STORE,prefix='verify-',suffix='.hfsx') as out:
        replay=Path(out.name)
        out.truncate(layout.data_length)
        sha=transfer(p,spans,out)
        out.flush();os.fsync(out.fileno())
        check(transfer(replay,spans)==sha,'new filesystem replay mismatch')
        fsck(replay,layout)
        (STORE/(replay.name+'.fsck')).unlink()
    report=dict(partition_bytes=layout.size,regions=layout.regions(),volume_sectors=layout.sectors,allocation_block=BLK,
                seed_ranges=len(spans),seed_bytes=used,newfs=True,fsck=True,replayed_fsck=True,physical_write_tested=False)
    meta=STORE/'seed.json'
    private_report=json.dumps(dict(**report,sha256=sha,ranges=spans),indent=2)+'\n'
    if meta.exists():check(meta.read_text()==private_report,'seed changed')
    else:
        with meta.open('x') as f:f.write(private_report);f.flush();os.fsync(f.fileno())
    (ROOT/'evidence/p1/store-seed.json').write_text(json.dumps(report,indent=2)+'\n')
    log('HFSX sparse seed and independent reconstruction PASS')
if __name__=='__main__':seed()
