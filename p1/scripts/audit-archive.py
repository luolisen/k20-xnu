#!/usr/bin/env python3
"""Replay the verified data stream to a disposable sparse regular file.
Audit the result with the host-native F2FS filesystem checker. Compare the
source checkpoint, all live file and node bits, and the archive coverage.
The only generated files with phone contents remain under FileVault.
"""
import argparse,hashlib,json,os,re,shutil,struct,subprocess,tempfile
from pathlib import Path
from recovery_archive import ARCHIVE,capacity,decode_plan,domain,geometry,plan
from snapshot import PRIVATE,ROOT,check
from lab_volume import ensure_private
from ios_images import digest
from pack_ram import P
from ram import backups_ok,log,PRE

def check_map(bitmap,spans,main):
    # F2FS numbers the first bit in each byte from the MSB.
    left=bytearray(bitmap)
    for off,n in spans:
        a=max(0,(off-main)//4096);b=min(len(left)*8,(off+n-main)//4096)
        if b<=a:continue
        while a%8 and a<b:
            left[a//8]&=~(128>>(a%8));a+=1
        if b-a>=8:
            stop=b-b%8
            left[a//8:stop//8]=bytes((stop-a)//8)
            a=stop
        while a<b:
            left[a//8]&=~(128>>(a%8));a+=1
    missing=sum(x.bit_count() for x in left)
    check(missing==0,f'{missing} allocated F2FS blocks absent from archive')
    return missing
def verify(run):
    d=ARCHIVE/run
    check(re.fullmatch('[0-9]{8}T[0-9]{6}Z',run) and d.resolve()==d and d.is_dir() and not d.stat().st_mode&0o077,'unexpected archive')
    for name in ['manifest.json','ranges.bin','domain.txt','superblocks.bin','userdata.stream','check.log']:
        f=d/name
        check(f.is_file() and f.stat().st_nlink==1 and f.resolve()==f and f.stat().st_uid==os.getuid() and not f.stat().st_mode&0o077,'archive path '+name)
    rec=json.loads((d/'manifest.json').read_text())
    check(rec['run']==run and rec['stream_verified'] and rec['block_readonly'] and rec['unmounted'] and rec['f2fs_dry_run'],'unverified capture')
    check(rec['source']==(PRE/'.target').read_text() and rec['boot_sha256']==digest(PRE/'boot.img'),'wrong device')
    for name,key in [('ranges.bin','ranges'),('domain.txt','domain'),('superblocks.bin','metadata')]:
        check(digest(d/name)==rec[key+'_sha256'],'metadata digest '+name)
    size,spans=decode_plan((d/'ranges.bin').read_bytes())
    fs,main=geometry((d/'superblocks.bin').read_bytes(),size)
    check(size==capacity()==rec['partition_bytes'] and fs==rec['filesystem_bytes'] and main==rec['metadata_bytes'],'archive geometry')
    check(domain((d/'domain.txt').read_text(),size,fs,main)==spans,'domain changed')
    total=sum(x[1] for x in spans)
    check(total==(d/'userdata.stream').stat().st_size==rec['covered_bytes'] and len(spans)==rec['ranges'],'archive size')
    return d,rec,spans
def replay(src,dest,size,spans,want):
    h=hashlib.sha256()
    with src.open('rb') as stream,dest.open('xb') as out:
        out.truncate(size)
        for off,n in spans:
            out.seek(off)
            while n:
                chunk=stream.read(min(n,4<<20));check(chunk,'short stream')
                h.update(chunk);out.write(chunk);n-=len(chunk)
        check(not stream.read(1) and h.hexdigest()==want,'archive stream mismatch')
        out.flush();os.fsync(out.fileno())
    check(dest.stat().st_size==size,'sparse file length')
    dest.chmod(0o400)
def reread(image,spans):
    h=hashlib.sha256()
    with image.open('rb') as f:
        for off,n in spans:
            f.seek(off)
            while n:
                chunk=f.read(min(n,4<<20));check(chunk,'short restore')
                h.update(chunk);n-=len(chunk)
    return h.hexdigest()
def run_audit(run):
    ensure_private();backups_ok()
    d,rec,spans=verify(run)
    check(shutil.disk_usage(d).free>rec['covered_bytes']+(18<<30),'insufficient scratch space')
    binary=P/'tools/f2fs-audit/fsck.f2fs'
    with tempfile.TemporaryDirectory(prefix='sparse-replay-',dir=d) as td:
        td=Path(td);path=td/'userdata.img'
        log('replaying confirmed ranges to a private sparse file')
        replay(d/'userdata.stream',path,rec['partition_bytes'],spans,rec['stream_sha256'])
        with path.open('rb') as f:check(f.read(8192)==(d/'superblocks.bin').read_bytes(),'header readback')
        child=subprocess.run([binary,'--dry-run','--no-kernel-check','-f',path],cwd=td,stdin=subprocess.DEVNULL,capture_output=True,timeout=240)
        text=child.stdout+child.stderr
        (d/'audit.log').write_bytes(text)
        check(child.returncode==0 and text.count(b'[Ok..]')>=8 and not re.search(rb'\[(Fail|FIX|ASSERT|ERROR)',text,re.I),'restored F2FS failed validation: status '+str(child.returncode))
        recs=re.findall(rb'P1 audit: allocated=(\d+) reserved=(\d+) checkpoint=(\d+) main=(\d+) map=(\d+)',text)
        check(len(recs)==1,'ambiguous fsck audit')
        used,reserved,cp,main,n=map(int,recs[0]);bitmap=(td/'verified.sit').read_bytes()
        source_cp=int(re.search(rb'valid_block_count matching with CP.*\[(0x[0-9a-fA-F]+)\]',(d/'check.log').read_bytes())[1],0)
        check(len(bitmap)==n and main*4096==rec['metadata_bytes'] and used+reserved==cp==source_cp,'checkpoint or main area mismatch')
        check(sum(i.bit_count() for i in bitmap)==used,'bitmap popcount')
        missing=check_map(bitmap,spans,rec['metadata_bytes'])
        log('allocated',used,'reserved but unassigned',reserved,'checkpoint',cp,'missing allocated',missing)
        check(reread(path,spans)==rec['stream_sha256'],'restored data changed')
        report=dict(run=run,partition_bytes=rec['partition_bytes'],archive_bytes=rec['covered_bytes'],ranges=len(spans),
                    primary_and_secondary_superblocks=True,fsck_dry_run=True,valid_blocks=cp,allocated_blocks=used,
                    unassigned_reservations=reserved,missing_allocated_blocks=missing,mac_sparse_restore_readback=True,
                    f2fs_source='06c027abc6153c4a97cba5317844e8dcaaee3cf7',device_restore_tested=False)
        (d/'audit.json').write_text(json.dumps(dict(**report,manifest_sha256=digest(d/'manifest.json'),checker_sha256=digest(binary)),indent=2)+'\n')
        (ROOT/f'evidence/p1/rollback-verified-{run}.json').write_text(json.dumps(report,indent=2)+'\n')
        log('sparse restore, filesystem and live block coverage PASS')
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('run')
    run_audit(ap.parse_args().run)
