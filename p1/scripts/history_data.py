#!/usr/bin/env python3
"""Cold K20 test files on the user's external ExFAT Data partition.
Require an encrypted HFSX image, verify by a second read-only attachment.
An internal inventory and key remain on FileVault. No phone access.
"""
import argparse,contextlib,ctypes,fcntl,hashlib,json,os,plistlib,re,secrets,shutil,stat,subprocess
from pathlib import Path
import zstandard
from snapshot import PRIVATE,check
from store_recovery import write_json,stamp
from ios_images import digest
D=PRIVATE/'history-data'
KEY=D/'archive.key'
META=D/'volume.json'
MP=D/'attached'
REL=Path('codex/k20-xnu-history/P1-history.sparsebundle')
BS=2**20
def info(path):
    return plistlib.loads(subprocess.check_output(['diskutil','info','-plist',path]))
def disk(root):
    d=info(root)
    check(root.is_mount() and root.resolve()==root and root.parent==Path('/Volumes') and
        d['MountPoint']==str(root) and d['FilesystemType']=='exfat' and d['VolumeName']=='Data' and
        not d['Internal'] and d['BusProtocol']=='USB' and d['Content']=='Microsoft Basic Data' and
        d['WritableVolume'] and d['PartitionMapPartition'],'expected external USB Data (ExFAT)')
    return d['VolumeUUID']
def secured(path):
    s=path.lstat()
    check(path.resolve()==path and s.st_uid==os.getuid() and not s.st_mode&0o077 and
        (stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink==1)),'unsafe private path '+path.name)
def create(root):
    uid=disk(root)
    dest=root/REL
    check(shutil.disk_usage(root).free>80<<30 and dest.resolve()==dest and
          not dest.parent.exists() and not D.exists(),'need a new location and 80 GiB available')
    D.mkdir(mode=0o700)
    with KEY.open('xb') as f:
        os.fchmod(f.fileno(),0o600);f.write(secrets.token_hex(40).encode());f.flush();os.fsync(f.fileno())
    dest.parent.mkdir(mode=0o700,parents=True)
    write_json(META,dict(uuid=uid,relative=str(REL),initial_free=shutil.disk_usage(PRIVATE).free,
                        external_free=shutil.disk_usage(root).free))
    subprocess.run(['hdiutil','create','-size','80g','-fs','Case-sensitive Journaled HFS+','-volname','K20History',
        '-type','SPARSEBUNDLE','-nospotlight','-encryption','AES-256','-stdinpass',dest],
        input=KEY.read_bytes()+b'\0',check=True,timeout=240)
def locate():
    for p in (D,KEY,META):secured(p)
    cfg=json.loads(META.read_bytes())
    check(cfg['relative']==str(REL) and len(KEY.read_bytes())==80,'wrong local configuration')
    root=Path(info(cfg['uuid'])['MountPoint'])
    check(disk(root)==cfg['uuid'] and (root/REL).is_dir() and (root/REL).resolve()==root/REL,'unmounted or wrong volume')
    image=root/REL
    enc=plistlib.loads(subprocess.check_output(['hdiutil','isencrypted','-plist',image]))
    check(enc.get('encrypted') is True,'archive must be encrypted')
    return image
@contextlib.contextmanager
def attached(writable=False):
    image=locate()
    MP.mkdir(mode=0o700,exist_ok=True)
    secured(MP)
    check(not MP.is_mount() and not any(MP.iterdir()),'history mount in use')
    options=[] if writable else ['-readonly']
    res=plistlib.loads(subprocess.check_output(['hdiutil','attach','-nobrowse','-owners','on','-mountpoint',MP,
         '-stdinpass','-plist',*options,image],input=KEY.read_bytes()+b'\0',timeout=120))
    dev,=[x['dev-entry'] for x in res['system-entities'] if x.get('mount-point')==str(MP)]
    try:
        v=info(MP)
        check(MP.is_mount() and MP.resolve()==MP and v['DeviceNode']==dev and v['FilesystemType']=='hfs' and
              v['VolumeName']=='K20History' and v['BusProtocol']=='Disk Image' and
              v['WritableVolume']==writable,'unexpected archive filesystem')
        yield MP
    finally:
        subprocess.run(['hdiutil','detach',dev],capture_output=True,check=True,timeout=120)
def files():
    # Leave the two active packages, rollback, service logs, all reference
    # firmware, original data, and candidates used in release audits in place.
    import store_package
    current=json.loads((PRIVATE/'store/last-completed.json').read_bytes())['package']
    parent=json.loads((PRIVATE/'store'/current/'package.json').read_bytes())['parent']
    check(current!=parent and parent,'no rollback package')
    for p in sorted((PRIVATE/'store').glob('20*/package.json')):
        if p.parent.name in (current,parent):continue
        base,meta=store_package.verify(p.parent.name)
        for name in sorted(['package.json',*meta['files']]):
            yield base/name,'share' if name=='system-radio.apfs' else 'copy'
    for p in sorted((PRIVATE/'data-lab').iterdir()):
        yield p,'move' if p.suffix in ('.cut','.recovered','.pack','.img') else 'copy'
    for p in sorted((PRIVATE/'runs').glob('*/ios.xnup')):
        q=p.parent
        if q.name>='20261220T150000Z' or not (q/'kernel.log').is_file():continue
        if any((q/x).exists() for x in ('interactive','candidate.json','installed-package','cold-after-hang.json')):continue
        if b'THE KERNEL HUNG' in (q/'kernel.log').read_bytes():continue
        yield p,'move'
def check_name(name,action):
    item=Path(name)
    check(str(item)==name and not item.is_absolute() and not set(item.parts)&{'..','.'} and
          ((re.fullmatch(r'store/[0-9]{8}T[0-9]{6}Z/[a-zA-Z0-9._-]+',name) and
             action==('share' if item.name=='system-radio.apfs' else 'copy')) or
           (re.fullmatch(r'data-lab/[a-zA-Z0-9._-]+',name) and
             action==('move' if item.suffix in ('.cut','.recovered','.pack','.img') else 'copy')) or
           (re.fullmatch(r'runs/[0-9]{8}T[0-9]{6}Z/ios\.xnup',name) and action=='move')),
          'file outside the cold archive scope')
    return PRIVATE/item
def object_path(base,key):
    check(re.fullmatch(r'[a-f0-9]{64}',key),'object digest')
    path=base/'objects'/(key+'.zst')
    check(path.resolve()==path,'symlink in archive')
    return path
def check_object(f,row,out=None):
    h=hashlib.sha256()
    n=0
    with f.open('rb') as z,zstandard.ZstdDecompressor().stream_reader(z) as r:
        while data:=r.read(BS):
            n+=len(data);check(n<=row['bytes'],'oversized object')
            h.update(data)
            if out is not None:out.write(data)
    check(n==row['bytes'] and h.hexdigest()==row['sha256'],'wrong archive content')
def pack():
    check(not (D/'index.json').exists(),'existing archive')
    saved={}
    unique=set()
    zstd=zstandard.ZstdCompressor(level=2,threads=2,write_checksum=True)
    with attached(True) as base:
        obj=base/'objects';obj.mkdir(exist_ok=True,mode=0o700)
        for p,action in files():
            secured(p)
            rel=str(p.relative_to(PRIVATE))
            check(check_name(rel,action)==p and p.is_file() and rel not in saved,'duplicate or unsafe file')
            st=p.stat()
            h=digest(p)
            row=dict(bytes=st.st_size,sha256=h,mode=stat.S_IMODE(st.st_mode),mtime_ns=st.st_mtime_ns,action=action)
            if h not in unique:
                dst=object_path(base,h)
                if not dst.exists():
                    tmp=obj/('.new-'+secrets.token_hex(8))
                    with p.open('rb') as src,tmp.open('xb') as output:
                        zstd.copy_stream(src,output,size=st.st_size)
                        output.flush();os.fsync(output.fileno())
                    tmp.replace(dst)
                else:check_object(dst,row)
                unique.add(h)
            saved[rel]=row
            if len(saved)%40==0:print('saved',len(saved),'files, unique objects',len(unique),flush=True)
        check(any(r['action']=='share' for r in saved.values()) and any(r['action']=='move' for r in saved.values()),'incomplete inventory')
        doc=dict(version=1,created=stamp(),files=saved)
        write_json(base/'index.json',doc)
        write_json(D/'index.json',doc)
    verify()
def inventory(base):
    index=D/'index.json';secured(index)
    check((base/'index.json').read_bytes()==index.read_bytes(),'history index changed')
    doc=json.loads(index.read_bytes())
    check(doc['version']==1,'unknown archive format')
    rows=doc['files']
    for k,row in rows.items():
        check_name(k,row['action'])
        check(row['mode'] in (0o600,0o700) and row['bytes']>=0,'bad file metadata')
    return rows
def verify():
    with attached() as base:
        rows=inventory(base)
        results={row['sha256']:row for row in rows.values()}
        for h,row in results.items():
            check_object(object_path(base,h),row)
        size=sum(object_path(base,h).stat().st_size for h in results)
    result=dict(archive_sha256=digest(D/'index.json'),files=len(rows),objects=len(results),compressed_bytes=size,
                logical_bytes=sum(r['bytes'] for r in rows.values()),verified=stamp())
    write_json(D/'verified.json',result)
    print('independent encrypted archive readback',len(rows),'files',len(results),'objects',size,'bytes')
    return result
@contextlib.contextmanager
def archived_lab_reader(path,sha256,expected_bytes):
    """Verify a migrated lab fixture, never put it back under the original name."""
    import tempfile
    secured(PRIVATE);secured(D)
    check(path.parent==PRIVATE/'data-lab' and path.suffix=='.pack' and
          not os.path.lexists(path) and re.fullmatch('[a-f0-9]{64}',sha256) and
          'FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True),
          'not a retired lab checkpoint')
    rel=path.relative_to(PRIVATE).as_posix()
    check(check_name(rel,'move')==path,'archive path mismatch')
    with (D/'access.lock').open('a') as lock,tempfile.TemporaryFile(dir=D) as f:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with attached() as base:
            rows=inventory(base)
            release=json.loads((D/'released.json').read_bytes())
            check(rel in release['moved'] and release['archive_sha256']==digest(D/'index.json'),
                  'not in verified migration')
            row=rows[rel]
            check(row['action']=='move' and row['sha256']==sha256 and row['bytes']==expected_bytes,
                  'wrong archived checkpoint')
            check_object(object_path(base,sha256),row,f)
        check(f.tell()==expected_bytes,'truncated archived checkpoint')
        f.seek(0)
        check(hashlib.file_digest(f,'sha256').hexdigest()==sha256,'fixture readback digest')
        f.seek(0)
        yield f

def restore(prefix):
    check(prefix and not prefix.startswith('/'),'specify relative file or folder')
    with attached() as base:
        rows=inventory(base)
        subset=[k for k in rows if k==prefix or k.startswith(prefix.rstrip('/')+'/')]
        check(subset,'no matching files')
        for k in subset:
            row=rows[k];dst=check_name(k,row['action'])
            secured(dst.parent)
            if os.path.lexists(dst):
                secured(dst);check(digest(dst)==row['sha256'],'different live file');continue
            temp=dst.parent/('.restore-'+secrets.token_hex(8))
            with temp.open('xb') as f:
                check_object(object_path(base,row['sha256']),row,f)
                os.fchmod(f.fileno(),row['mode']);f.flush();os.fsync(f.fileno())
            os.utime(temp,ns=(row['mtime_ns'],)*2)
            check(digest(temp)==row['sha256'],'failed restore readback')
            os.link(temp,dst);temp.unlink()
        print('verified or restored',len(subset),'files')

def release():
    """Retire only verified lab images and obsolete pre-installation RAM payloads.
    Keep post-installation evidence online, including trial and modem fixtures."""
    import store_package
    check(not (D/'released.json').exists(),'already released')
    report=verify()
    cfg=json.loads(META.read_bytes())
    current=json.loads((PRIVATE/'store/last-completed.json').read_bytes())['package']
    active,meta=store_package.verify(current)
    parent=meta['parent']
    store_package.verify(parent)
    src=active/'system-radio.apfs'
    first=json.loads((PRIVATE/'rollback'/json.loads((PRIVATE/'store/last-completed.json').read_bytes())['rollback']/'frozen.json').read_bytes())['operation']
    check(re.fullmatch(r'\d{8}T\d{6}Z',first),'invalid first installation')
    moved=[];shared=[]
    with attached() as base:
        rows=inventory(base)
        check(report['archive_sha256']==digest(D/'index.json'),'inventory changed')
        for k,row in rows.items():
            action=row['action']
            dest=check_name(k,action)
            if action=='copy':continue
            if action=='move' and k.startswith('runs/') and dest.parent.name>=first:continue
            if action=='share':
                check(dest.parent.name not in (current,parent) and row['sha256']==meta['record']['system_sha256'],
                      'not a cold duplicate')
            if action=='move' and not os.path.lexists(dest):
                check((D/'in-progress.json').exists() and k in json.loads((D/'in-progress.json').read_bytes())['retiring'],'unexpected missing input')
                continue
            secured(dest)
            st=dest.stat()
            check((st.st_mtime_ns,st.st_size)==(row['mtime_ns'],row['bytes']) and digest(dest)==row['sha256'],
                  'cold input changed '+k)
        retiring=[k for k,row in rows.items() if row['action']=='move' and
                  (k.startswith('data-lab/') or Path(k).parent.name<first)]
        write_json(D/'in-progress.json',dict(retiring=retiring,archive=report['archive_sha256']))
        for k,row in rows.items():
            dst=check_name(k,row['action'])
            if row['action']=='share':
                secured(dst)
                temp=dst.parent/('.shared-'+secrets.token_hex(8))
                store_package.clone_system(src,temp)
                os.utime(temp,ns=(row['mtime_ns'],)*2)
                check(digest(temp)==row['sha256'] and dst.stat().st_mtime_ns==row['mtime_ns'],'copy-on-write mismatch')
                temp.replace(dst)
                store_package.verify(dst.parent.name,full=False)
                shared.append(k)
                print('verified independent local clone',len(shared),flush=True)
            elif k in retiring:
                if os.path.lexists(dst):
                    secured(dst)
                    check(dst.stat().st_mtime_ns==row['mtime_ns'] and digest(dst)==row['sha256'],'input changed during migration')
                    check_object(object_path(base,row['sha256']),row)
                    dst.unlink()
                moved.append(k)
    for name in (current,parent):store_package.verify(name)
    report.update(completed=stamp(),moved=moved,independent_clones=shared,
                  logical_retired_bytes=sum(rows[k]['bytes'] for k in moved),
                  shared_bytes=sum(rows[k]['bytes'] for k in shared),
                  initial_free=cfg['initial_free'],remaining_free=shutil.disk_usage(PRIVATE).free,
                  external_free=shutil.disk_usage(locate()).free)
    write_json(D/'released.json',report)
    (D/'in-progress.json').unlink()
    print('released',len(moved),'archived files and',len(shared),'shared copies, internal free delta',report['remaining_free']-report['initial_free'])

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['init','inspect','pack','verify','restore','release'])
    parser.add_argument('--volume',type=Path)
    parser.add_argument('--path')
    a=parser.parse_args()
    secured(PRIVATE)
    check('FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True),'FileVault required')
    if a.action=='init':create(a.volume)
    lock=(D/'access.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if a.action=='pack':return pack()
    if a.action=='release':return release()
    if a.action=='verify':return verify()
    if a.action=='restore':return restore(a.path)
    with attached() as root:
        print('Verified encrypted external history on Data, read only',locate(),list(x.name for x in root.iterdir())[:8])
if __name__=='__main__':main()
