#!/usr/bin/env python3
"""Append-only P1 backup on encrypted Data. Never moves inputs or opens the phone.

The cold-history archive and its index remain untouched. Each new section is
verified after detach and read-only reattach. Restoration only targets a new,
private staging directory. Sparse seed holes are represented explicitly.
"""
import argparse,errno,fcntl,hashlib,json,os,re,secrets,shutil,stat,subprocess,tempfile
from pathlib import Path
import zstandard
import history_data as history
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from store_recovery import stamp,write_json
from ios_images import digest

GROUPS={
    'base': ['private/'+n for n in ('pre-p1','rollback','metadata','rtc','audio','front-motor','user-radio','offline-file')]
            +['work/'+n for n in ('cache','private','downloads')],
    'packages':['private/store','private/sources','private/data-lab','work/out/ram','work/out/uefi','work/out/board'],
    'trials':['private/runs','private/observations','work/out/validated'],
    'project':['project','work/logs','work/out/gnss','work/out/probes','work/out/ios','work/src/qcom-loc-ref',
               'work/out/handoff-drivers'],
}
ROOTS={'private':PRIVATE,'work':P,'project':ROOT}
LOCAL=history.D/'handoffs'
MIB=1024*1024

def checked_key(name,group):
    p=Path(name)
    check(str(p)==name and not p.is_absolute() and len(p.parts)>1 and not set(p.parts)&{'..','.'} and
          '\0' not in name and any(name.startswith(k+'/') for k in GROUPS[group]),'outside archive scope')
    return p

def collect(group):
    for folder in GROUPS[group]:
        key,_,sub=folder.partition('/')
        parent=ROOTS[key];root=parent/sub
        check(root.is_dir() and root.resolve()==root,'missing input group '+folder)
        for d,dirs,files in os.walk(root,onerror=lambda e:(_ for _ in ()).throw(e)):
            dirs.sort()
            for item in dirs:
                check(not (Path(d)/item).is_symlink(),'linked directory inside archive source')
            for item in sorted(files):
                if item=='.DS_Store' or item.startswith('._') or item.endswith('.pyc'):continue
                if key=='project' and item.startswith('session-archive-') and item.endswith('.json'):continue
                p=Path(d)/item
                name=key+'/'+p.relative_to(parent).as_posix()
                checked_key(name,group)
                check(p.resolve()==p and p.is_file(),'nonregular input '+name)
                yield name,p

def extents(f,size,sparse):
    if not sparse:return [(0,size)] if size else []
    spans=[];pos=0
    while pos<size:
        try:a=os.lseek(f.fileno(),pos,os.SEEK_DATA)
        except OSError as e:
            if e.errno==errno.ENXIO:break
            raise
        b=os.lseek(f.fileno(),a,os.SEEK_HOLE)
        check(pos<=a<b<=size and len(spans)<100000,'invalid sparse file')
        spans.append((a,b-a));pos=b
    return spans

def signature(st):
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode

def validate(row):
    check(type(row['size']) is int and 0<=row['size']<1<<43 and 0<=row['mode']<=0o777 and
          type(row['mtime_ns']) is int and len(row['spans'])<100001,'invalid file metadata')
    end=total=0
    for off,n,h in row['spans']:
        check(type(off) is int and type(n) is int and end<=off and n>0 and off+n<=row['size'] and
              re.fullmatch('[0-9a-f]{64}',h),'overlapping or malformed extent')
        end=off+n;total+=n
    check(row['sparse'] or total==row['size'],'unrecorded bytes in a regular file')
    return total

def stream(src,length):
    while length:
        chunk=src.read(min(length,2*MIB))
        check(chunk,'short archive source')
        length-=len(chunk)
        yield chunk

def object_path(base,h):
    check(re.fullmatch('[a-f0-9]{64}',h),'bad object name')
    dst=base/'objects'/h[:2]/(h+'.zst')
    check(dst.resolve()==dst,'external object link')
    return dst

def save_file(folder,src,codec,sparse=False):
    before=src.lstat()
    check(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid(),'unexpected file ownership or type')
    row=dict(size=before.st_size,mode=before.st_mode&0o777,mtime_ns=before.st_mtime_ns,spans=[],sparse=sparse)
    with os.fdopen(os.open(src,os.O_RDONLY|os.O_NOFOLLOW),'rb',buffering=0) as f:
        check(signature(before)==signature(os.fstat(f.fileno())),'source replaced before backup')
        for off,n in extents(f,row['size'],sparse):
            f.seek(off)
            h=hashlib.sha256()
            for block in stream(f,n):h.update(block)
            sha=h.hexdigest()
            dst=object_path(folder,sha)
            if not dst.exists():
                dst.parent.mkdir(exist_ok=True,parents=True,mode=0o700)
                check(shutil.disk_usage(folder).free>n+2**30,'encrypted volume short on space')
                tmp=dst.with_name('.partial-'+secrets.token_hex(8))
                try:
                    f.seek(off)
                    with tmp.open('xb') as out:
                        with codec.stream_writer(out,size=n,closefd=False) as z:
                            for block in stream(f,n):z.write(block)
                    os.link(tmp,dst)
                finally:tmp.unlink(missing_ok=True)
            check(dst.is_file() and dst.stat().st_size>0,'object unavailable')
            row['spans'].append((off,n,sha))
        check(signature(before)==signature(os.fstat(f.fileno()))==signature(src.lstat()),'changed during backup')
    validate(row)
    return row

def check_and_copy(base,row,out=None,verified=None):
    validate(row)
    for off,n,h in row['spans']:
        if verified is not None and h in verified:
            check(out is None and verified[h]==n,'conflicting object size');continue
        src=object_path(base,h)
        if out is not None:out.seek(off)
        history.check_object(src,dict(sha256=h,bytes=n),out)
        if verified is not None:verified[h]=n
    if out is not None:
        out.truncate(row['size']);out.flush();os.fsync(out.fileno())

def locations(mp,label,group):
    check(re.fullmatch('[0-9]{8}T[0-9]{6}Z',label) and group in GROUPS,'invalid handoff name')
    base=mp/'handoffs'/label
    local=LOCAL/label
    check(base.resolve()==base and local.resolve()==local,'linked snapshot directory')
    return base,local

def open_index(mp,label,group):
    base,local=locations(mp,label,group)
    name=group+'.json'
    history.secured(local/name)
    check((base/name).is_file() and (base/name).resolve()==base/name and
          (local/name).read_bytes()==(base/name).read_bytes(),'index copy mismatch')
    doc=json.loads((local/name).read_bytes())
    check(doc['version']==1 and doc['label']==label and doc['group']==group and doc['files'],'wrong index')
    for name,row in doc['files'].items():
        checked_key(name,group);validate(row)
        check(row['sparse']==(name=='private/store/empty.hfsx'),'unexpected sparse source')
    return base,local,doc

def pack(label,group):
    with history.attached(True) as mp:
        history.inventory(mp)
        base,local=locations(mp,label,group)
        for folder in (base,local):folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        name=group+'.json'
        check(not os.path.lexists(base/name) and not os.path.lexists(local/name),'snapshot section already finalized')
        codec=zstandard.ZstdCompressor(level=2,threads=2,write_checksum=True)
        saved={};start=stamp()
        for key,p in collect(group):
            check(key not in saved,'repeated input path')
            saved[key]=save_file(base,p,codec,key=='private/store/empty.hfsx')
            if len(saved)%1000==0 or saved[key]['size']>2**30:print(group,'files',len(saved),'at',stamp(),flush=True)
        check(saved and all(any(k.startswith(prefix+'/') for k in saved) for prefix in GROUPS[group]),'empty archive source')
        doc=dict(version=1,label=label,group=group,started=start,completed=stamp(),files=saved)
        write_json(base/name,doc);write_json(local/name,doc)
    return verify(label,group)

def verify(label,group):
    verified={}
    with history.attached() as mp:
        history.inventory(mp)
        base,local,doc=open_index(mp,label,group)
        for key,row in doc['files'].items():check_and_copy(base,row,verified=verified)
        packed=sum(object_path(base,h).stat().st_size for h in verified)
        logical=sum(v['size'] for v in doc['files'].values())
        raw=sum(validate(r) for r in doc['files'].values())
        index=digest(local/(group+'.json'))
    receipt=dict(label=label,group=group,index_sha256=index,files=len(doc['files']),objects=len(verified),
        logical_bytes=logical,source_data_bytes=raw,unique_data_bytes=sum(verified.values()),compressed_bytes=packed,
        read_only_remount=True,verified=stamp(),device_access=False)
    write_json(local/(group+'.verified.json'),receipt)
    write_json(ROOT/f'evidence/p1/session-archive-{label}-{group}.json',receipt)
    print(json.dumps(receipt,separators=(',',':')),flush=True)
    return receipt

def restore(label,group,prefix):
    check(prefix and (prefix in GROUPS[group] or checked_key(prefix,group)),'specify a path in this section')
    with history.attached() as mp:
        base,local,doc=open_index(mp,label,group)
        subset={k:v for k,v in doc['files'].items() if k==prefix or k.startswith(prefix+'/')}
        check(subset and sum(validate(r) for r in subset.values())+(2<<30)<shutil.disk_usage(local).free,
              'no matching files or insufficient local space')
        target=Path(tempfile.mkdtemp(prefix='restored-',dir=local))
        for key,row in subset.items():
            dst=target/key;dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            check(dst.resolve()==dst,'invalid restore destination')
            with dst.open('xb') as out:check_and_copy(base,row,out)
            os.chmod(dst,row['mode']);os.utime(dst,ns=(row['mtime_ns'],)*2)
        print('Restored',len(subset),'files to a new staging directory',target)
        return target

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['pack','verify','restore','inventory'])
    ap.add_argument('label');ap.add_argument('group',choices=sorted(GROUPS));ap.add_argument('--path')
    a=ap.parse_args();os.umask(0o077)
    history.secured(PRIVATE);history.secured(history.D)
    check('FileVault is On' in subprocess.check_output(['fdesetup','status'],text=True),'private volume unavailable')
    if a.action=='inventory':
        rows=list(collect(a.group));print(a.group,len(rows),'files',sum(p.stat().st_size for _,p in rows),'logical bytes');return
    with (history.D/'access.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action=='restore':restore(a.label,a.group,a.path)
        elif a.action=='pack':pack(a.label,a.group)
        else:verify(a.label,a.group)

if __name__=='__main__':main()
