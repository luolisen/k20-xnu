#!/usr/bin/env python3
"""Private HFSX checkpoints. Android is the sole writer of ordinary F2FS files.
Never open a phone block device for writing. Never promote a dirty checkpoint.
"""
import argparse,contextlib,fcntl,hashlib,json,os,plistlib,re,secrets,struct,subprocess,zlib
from pathlib import Path
from snapshot import PRIVATE,check
from local_cache import REMOTE,setup,install_reader,bind_geometry,descriptor,shell
from ios_images import digest
LAB=PRIVATE/'data-lab'
SIZE=512<<20
SEED=LAB/'seed-hfsx.img'

def ensure_private():
    os.umask(0o077)
    check('FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True),'FileVault required')
    LAB.mkdir(mode=0o700,exist_ok=True)
    for p in (PRIVATE,LAB):
        check(p.resolve()==p and p.is_dir() and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077,'private directory required')

def validate_file(p):
    check(p.parent==LAB and p.resolve()==p and p.is_file() and not p.is_symlink() and
          p.stat().st_uid==os.getuid() and p.stat().st_nlink==1 and not p.stat().st_mode&0o077 and
          p.stat().st_size==SIZE,'unexpected lab image')

def header_ok(primary,secondary):
    def geom(h):
        return len(h)==512 and h[:4]==b'HX\0\5' and struct.unpack_from('>II',h,40)==(4096,SIZE//4096)
    check(geom(primary) and geom(secondary),'invalid HFSX volume geometry')
    flags=struct.unpack_from('>I',primary,4)[0]
    check(flags&0xe100==0x2100,'HFSX volume not clean and journaled')

def headers(p):
    validate_file(p)
    with p.open('rb') as f:
        f.seek(1024);primary=f.read(512)
        f.seek(-1024,2);secondary=f.read(512)
    header_ok(primary,secondary)

def plist(*args):
    return plistlib.loads(subprocess.check_output(args,stderr=subprocess.PIPE,timeout=45))

@contextlib.contextmanager
def disk_image(p,write=False):
    validate_file(p)
    opts=() if write else ('-readonly',)
    result=plist('hdiutil','attach','-nomount','-noverify','-noautofsck',*opts,'-imagekey','diskimage-class=CRawDiskImage',str(p),'-plist')
    disk,=[item['dev-entry'] for item in result['system-entities'] if 'dev-entry' in item]
    check(re.fullmatch(r'/dev/disk[0-9]+',disk),'unexpected disk image device')
    try:
        matched=[im for im in plist('hdiutil','info','-plist')['images'] if im['image-path']==str(p)]
        check(len(matched)==1 and [i.get('dev-entry') for i in matched[0]['system-entities']]==[disk],'disk image changed')
        d=plist('diskutil','info','-plist',disk)
        check(d['WholeDisk'] and d['TotalSize']==SIZE and d['VirtualOrPhysical']=='Virtual' and d['BusProtocol']=='Disk Image'
              and d['WritableMedia']==write and not d.get('MountPoint') and not d['Internal'],'refuse non-lab device')
        yield disk.replace('/dev/disk','/dev/rdisk')
    finally:
        subprocess.run(['hdiutil','detach',disk],check=True,capture_output=True,timeout=45)

def fsck(p):
    ensure_private();headers(p)
    with disk_image(p) as raw:
        child=subprocess.run(['/sbin/fsck_hfs','-fn',raw],capture_output=True,timeout=120)
    log=child.stdout+child.stderr
    p.with_suffix('.fsck').write_bytes(log)
    check(child.returncode==0 and b'appears to be OK' in log and b'Checking catalog file' in log and b'Checking volume bitmap' in log,'HFSX check failed')
    print('HFSX 512 MiB, journal, catalog and bitmap clean',flush=True)

def seed():
    ensure_private()
    if not SEED.exists():
        with SEED.open('xb') as f:f.truncate(SIZE);f.flush();os.fsync(f.fileno())
        with disk_image(SEED,True) as raw:
            subprocess.run(['/sbin/newfs_hfs','-s','-J','8m','-U','0','-G','0','-M','0755','-b','4096','-v','K20Data',raw],check=True)
    fsck(SEED)
    rec=SEED.with_suffix('.json')
    if not rec.exists():record(SEED,0,None)
    return verify(0)

def path_for(g):
    check(type(g)==int and 0<=g<100000,'invalid generation')
    return LAB/(f'checkpoint-{g:05d}.img' if g else SEED.name)

def record(path,g,parent):
    headers(path)
    check(path_for(g)==path and ((g==0 and parent is None) or (g>0 and re.fullmatch('[0-9a-f]{64}',parent))),'invalid parent')
    data={'generation':g,'parent':parent,'sha256':digest(path),'bytes':SIZE}
    with path.with_suffix('.json').open('x') as f:json.dump(data,f,indent=2);f.flush();os.fsync(f.fileno())

def verify(g):
    ensure_private();p=path_for(g)
    headers(p);rec=json.loads(p.with_suffix('.json').read_text())
    check(rec['generation']==g and rec['bytes']==SIZE and rec['sha256']==digest(p),'checkpoint changed')
    if g:
        prev=path_for(g-1)
        check(prev.is_file() and rec['parent']==json.loads(prev.with_suffix('.json').read_text())['sha256'],'wrong checkpoint chain')
    return p

def install(p,*,shadow=False,cut=None):
    setup()
    if cut:
        import journal_trial
        check(shadow and journal_trial.verify(cut)[0]==p,'only an audited RAM snapshot is allowed')
    elif shadow:
        import shadow_volume as packed
        validate_file(p)
        check(re.fullmatch('shadow-[0-9]{5}'+r'\.pack',p.name) and packed.verify(int(p.stem.split('-')[1]))==p,'verified sparse input required')
    else:headers(p)
    h=digest(p);remote=REMOTE+'/'+h+'.hfsx'
    if shell(f'if [ -e {remote} ]; then echo exists; fi')!='exists':
        tmp=remote+'.'+secrets.token_hex(6)+'.part'
        with p.open('rb') as f:
            shell(f'umask 077; set -C; cat >{tmp} && sync',timeout=240,stdin=f)
        check(shell(f'test ! -L {tmp} && stat -c %s:%u:%a:%h {tmp}')==f'{SIZE}:0:600:1','bad received volume')
        check(shell(f'sha256sum {tmp}',timeout=100).split()[0]==h,'phone data integrity')
        shell(f'test ! -e {remote} && mv -n {tmp} {remote} && sync')
    check(shell(f'test ! -L {remote} && stat -c %s:%u:%a:%h {remote}')==f'{SIZE}:0:600:1','wrong lab file')
    check(shell(f'sha256sum {remote}',timeout=100).split()[0]==h,'stored volume changed')
    return h

def lab_map(p,full=True,*,shadow=False,cut=None):
    h=install(p,shadow=shadow,cut=cut)
    cmd=install_reader()+' '+h+' '
    raw=shell(cmd+('audit-data' if full else 'map-data'),timeout=240)
    check(raw==shell(cmd+'map-data'),'data file moved')
    rows=raw.splitlines();meta=rows.pop().split()
    geo=bind_geometry()
    check(meta==['OK',str((geo[1]-geo[0]+1)*4096),str(SIZE),str(len(rows))],'bad lab map')
    crc=0
    with p.open('rb') as src:
        while block:=src.read(4<<20):crc=zlib.crc32(block,crc)
    extents=[tuple(map(int,line.split())) for line in rows]
    desc=descriptor(geo,SIZE,crc,extents)
    print('Android private HFSX file verified, extents',len(extents),'physical audit',int(full),flush=True)
    return desc

def prepare(dest,g):
    p=verify(g)
    check(dest.resolve()==dest and dest.parent==PRIVATE/'runs' and not path_for(g+1).exists(),'run path or generation collision')
    fsck(p)
    key=secrets.token_hex(16)
    m=dest/'lab.map';m.write_bytes(lab_map(p)+key.encode())
    (dest/'lab.json').write_text(json.dumps({'generation':g,'parent':digest(p)}))
    return m

def collect(serial,dest,raw):
    import ram
    check(serial=='xnuloader' and dest.parent==PRIVATE/'runs' and dest.resolve()==dest,'unknown target')
    info=json.loads((dest/'lab.json').read_text());g=info['generation']
    key=(dest/'lab.map').read_bytes()[-32:].decode('ascii')
    check(re.fullmatch('[0-9a-f]{32}',key),'bad run ticket')
    match=re.search(rb'P1 lab: returned HFSX bytes=(\d+) crc=([0-9a-f]+)\b',raw)
    check(match and int(match[1])==SIZE and b'panic(cpu' not in raw,'no clean HFSX returned')
    dst=path_for(g+1);temp=LAB/(dest.name+'.part')
    check(not dst.exists() and not temp.exists() and not temp.is_symlink(),'destination already exists')
    ram.fb(serial,'oem','p1data',key,timeout=12)
    ram.fb(serial,'get_staged',temp,timeout=240)
    validate_file(temp)
    crc=0
    with temp.open('rb') as f:
        while block:=f.read(4<<20):crc=zlib.crc32(block,crc)
        os.fsync(f.fileno())
    check(crc==int(match[2],16),'USB return CRC mismatch')
    fsck(temp)
    check(info['parent']==digest(verify(g)) and digest(temp)!=info['parent'],'unchanged checkpoint or parent mismatch')
    temp.rename(dst);temp.with_suffix('.fsck').rename(dst.with_suffix('.fsck'))
    record(dst,g+1,info['parent']);verify(g+1)
    (dest/'lab-received').write_text(str(g+1)+'\n')
    ram.log('HFSX readback PASS generation',g+1,'bytes',SIZE,'CRC and fsck OK')
    return dst

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['seed','audit','verify']);ap.add_argument('-g',type=int,default=0)
    a=ap.parse_args();ensure_private()
    if a.action=='seed':seed()
    if a.action=='verify':fsck(verify(a.g))
    if a.action=='audit':
        lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        lab_map(verify(a.g))
