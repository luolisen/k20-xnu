#!/usr/bin/env python3
"""Offline, allocation-aware rollback archive. All output is private. No phone data writes.
Boot the saved TWRP, unmount user data, enforce BLKROSET, check F2FS, record
Partclone's domain, copy exactly those regions and verify a second phone-side
read. Include the complete footer and all metadata irrespective of allocation.
"""
import argparse,fcntl,hashlib,json,os,re,shutil,struct,subprocess,tarfile,tempfile,time
from datetime import datetime,timezone
from pathlib import Path
import ram,rescue
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest
from local_cache import bind_geometry
from lab_volume import ensure_private
TMP='/tmp/k20-rollback'
DATA='/dev/block/sda31'
ARCHIVE=PRIVATE/'rollback'
RUNTIME=P/'cache/recovery-tools.tar'
HEAD=struct.Struct('<8sQQ')
EXT=struct.Struct('<QQ')
def domain(text,size,fs_bytes,main):
    check(size>=fs_bytes>main>0 and (size|fs_bytes|main)%4096==0 and size-fs_bytes<=64<<20,'unexpected F2FS size')
    check(text.startswith('# Domain logfile created by partclone.f2fs '),'not a partclone domain')
    lines=[s.split() for s in text.splitlines() if s.strip() and not s.startswith('#')]
    check(lines and len(lines[0])==2 and lines[0][1]=='?' and int(lines[0][0],0) in (size,fs_bytes),'domain size mismatch')
    pos=0;ranges=[]
    for row in lines[1:]:
        check(len(row)==3 and all(re.fullmatch('0x[a-fA-F0-9]{1,16}',x) for x in row[:2]) and row[2] in ('+','?'),'malformed map')
        off,n=map(lambda x:int(x,16),row[:2])
        check(pos==off and n>0 and (off|n)%4096==0 and n<=size-off,'overlap, gap or alignment')
        if row[2]=='+':ranges.append((off,off+n))
        pos=off+n
    check(pos==int(lines[0][0],0) and ranges and ranges[0][0]==0 and ranges[0][1]>=main,'metadata or coverage missing')
    # Preserve trailing alignment/crypto data even if reported unallocated.
    ranges.append((min(fs_bytes,max(0,size-(16<<20))),size))
    result=[]
    for start,stop in sorted(ranges):
        if result and start<=result[-1][1]:result[-1]=(result[-1][0],max(result[-1][1],stop))
        else:result.append((start,stop))
    check(0<len(result)<=2000000,'range count')
    return [(lo,hi-lo) for lo,hi in result]
def plan(size,spans):
    prev=-1
    check(0<len(spans)<=2000000 and size>0 and size%4096==0 and size<1<<43,'invalid plan')
    for off,n in spans:
        check(off>prev and n>0 and (off|n)%4096==0 and n<=size-off,'range check')
        prev=off+n
    check(spans[0][0]==0 and prev==size,'edges missing')
    return HEAD.pack(b'K20BACK1',size,len(spans))+b''.join(EXT.pack(*x) for x in spans)
def decode_plan(raw):
    magic,size,count=HEAD.unpack_from(raw)
    check(magic==b'K20BACK1' and count<=2000000 and len(raw)==HEAD.size+count*EXT.size,'plan header')
    spans=list(EXT.iter_unpack(raw[HEAD.size:]))
    check(plan(size,spans)==raw,'plan mismatch')
    return size,spans
def capacity():
    a,b,*_=bind_geometry()
    return (b-a+1)*4096
def geometry(blocks,size):
    check(len(blocks)==8192,'short F2FS header')
    a,b=blocks[1024:4096],blocks[5120:8192]
    check(a==b and a[:4]==bytes.fromhex('1020f5f2'),'F2FS superblocks')
    check(struct.unpack_from('<I',a,16)[0]==12,'F2FS block size')
    count=struct.unpack_from('<Q',a,36)[0]
    main=struct.unpack_from('<I',a,92)[0]
    check(0<main<count<=size//4096,'F2FS size')
    return count*4096,main*4096
def shell(cmd,timeout=60):
    r=subprocess.run(['adb','-d','shell','-T',cmd],stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout)
    check(r.returncode==0,'recovery command failed (status %d)'%r.returncode)
    return r.stdout.decode(errors='strict').strip()
def push(src,dest,mode='600'):
    check(src.is_file() and not src.is_symlink() and re.fullmatch('[A-Za-z0-9._-]+',dest) and dest not in ('.','..'),'invalid input')
    dst=TMP+'/'+dest
    with src.open('rb') as f:
        r=subprocess.run(['adb','-d','shell','-T',f'umask 077; set -C; cat > {dst} && chmod {mode} {dst}'],
                         stdin=f,capture_output=True,timeout=90)
    check(r.returncode==0 and not r.stdout and shell('sha256sum '+dst).split()[0]==digest(src),'recovery tool verification '+dest)
def runtime():
    with tempfile.TemporaryDirectory(dir=P/'tmp') as d,tarfile.open(RUNTIME,'r:') as tf:
        base=Path(d);files={}
        for m in tf:
            if m.isdir() and m.name=='.':continue
            name=m.name.removeprefix('./')
            check(m.isfile() and m.size<12<<20 and re.fullmatch('[a-zA-Z0-9_-][A-Za-z0-9._-]+',name) and name not in files,'unsafe runtime member')
            f=base/name;f.write_bytes(tf.extractfile(m).read());files[name]=f
        sums=files.pop('SHA256SUMS').read_text()
        check({f: digest(p) for f,p in files.items()}=={line.split()[1]:line.split()[0] for line in sums.splitlines()},'runtime checksum')
        check(sums==(ROOT/'p1/vm/recovery-runtime.sha256').read_text(),'runtime changed, compare with VM build')
        check('partclone.f2fs' in files and 'fsck.f2fs' in files and 'ld-linux-aarch64.so.1' in files,'incomplete runtime')
        for n,f in files.items():push(f,n,'700')
        push(P/'out/probes/backup-reader','reader','700')
def guard(ro=True):
    check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and shell('id -u')=='0' and shell('getprop ro.twrp.version').startswith('3.7.1'),'wrong recovery')
    check(shell('readlink -f /dev/block/bootdevice/by-name/userdata')==DATA and int(shell('blockdev --getsize64 '+DATA))==capacity(),'unexpected userdata')
    if ro:
        dev=shell('cat /sys/class/block/sda31/dev')
        check(re.fullmatch('[0-9]+:[0-9]+',dev) and not any(l.split()[2]==dev for l in shell('cat /proc/self/mountinfo').splitlines()),'volume still mounted')
        check(shell('blockdev --getro '+DATA)=='1','read-only device required')
def linux(tool):
    check(tool in ('partclone.f2fs','fsck.f2fs'),'unknown tool')
    return f'cd {TMP} && env -i PATH=/system/bin:/sbin:/bin LC_ALL=C TMPDIR={TMP} ./ld-linux-aarch64.so.1 --inhibit-cache --library-path {TMP} {TMP}/{tool}'
def prep(out):
    info=rescue.verify_recovery()
    check(info['same_usb_identity'] and info['tmp_filesystem']=='tmpfs' and info['memory_mib']>=1536,'recovery identity or RAM')
    guard(False)
    shell('umask 077; mkdir -m 700 '+TMP)
    check(shell('stat -f -c %T '+TMP)=='tmpfs' and shell('readlink -f '+TMP)==TMP,'RAM workspace')
    runtime()
    ram.log('recovery tools in tmpfs, hashes verified')
    for tool in ['partclone.f2fs','fsck.f2fs']:
        version=shell(linux(tool)+(' -v' if tool.startswith('part') else ' -V')+' 2>&1 || true')
        check('partclone : v0.3.' in version.lower() if tool.startswith('part') else 'fsck.f2fs' in version.lower(),'binary runtime unavailable: '+tool+' '+version[:110])
    if '/data' in info['mounts']:
        check(info['mounts']['/data']=='f2fs','different live filesystem')
        shell('sync; if command -v twrp >/dev/null; then twrp unmount data >/dev/null 2>&1 || true; fi',90)
        if any(l.split()[1]=='/data' for l in shell('cat /proc/mounts').splitlines()):shell('umount /data',60)
    dev=shell('cat /sys/class/block/sda31/dev')
    check(not any(l.split()[2]==dev for l in shell('cat /proc/self/mountinfo').splitlines()),'data or child mounts remain')
    shell('blockdev --setro '+DATA)
    guard()
    ram.log('userdata unmounted and kernel-enforced read-only')
    first=rescue.query('dd if='+DATA+' bs=4096 count=2 2>/dev/null')
    fs,main=geometry(first,capacity())
    (out/'superblocks.bin').write_bytes(first)
    ram.log('both F2FS superblocks match, metadata span MiB',main>>20)
    return fs,main
def inspect(out,fs,main):
    guard()
    # The phone block device itself is write protected, as well as fsck --dry-run.
    for name,command in [('check',linux('fsck.f2fs')+f' --dry-run --no-kernel-check -f {DATA}'),
                         ('domain',linux('partclone.f2fs')+f' -D -q -s {DATA} -o {TMP}/domain -L {TMP}/map.log')]:
        result=shell(f'({command}) >{TMP}/{name}.out 2>&1; echo $?',timeout=600)
        record=rescue.query(f'cat {TMP}/{name}.out',90)
        (out/(name+'.log')).write_bytes(record)
        check(result=='0',name+' failed, private logs retained')
        if name=='check':
            check(record.count(b'[Ok..]')>=8 and b'SIT valid block bitmap checking' in record and
                  b'valid_block_count matching with CP' in record and not re.search(rb'\[(Fail|FIX|ASSERT|ERROR)',record,re.I),'F2FS needs inspection')
        else:
            check(b'successfully mapped' in record.lower(),'partclone incomplete')
        guard()
        ram.log(name,'completed on write-protected device')
    raw=rescue.query('cat '+TMP+'/domain',90)
    (out/'domain.txt').write_bytes(raw)
    spans=domain(raw.decode(),capacity(),fs,main)
    data=plan(capacity(),spans)
    (out/'ranges.bin').write_bytes(data)
    push(out/'ranges.bin','ranges.bin')
    total=sum(n for _,n in spans)
    ram.log('verified rollback map',len(spans),'ranges,',total,'bytes')
    return spans
def capture(out,spans):
    size=sum(n for _,n in spans)
    free=shutil.disk_usage(out).free
    check(0<size<=free-(28<<30),'not enough FileVault space for rollback image')
    guard()
    src=f'{TMP}/reader {TMP}/ranges.bin {DATA}'
    dest=out/'userdata.stream'
    check(not dest.exists(),'archive already exists')
    started=time.monotonic();h=hashlib.sha256()
    with (out/'reader.stderr').open('xb') as err, (out/'userdata.partial').open('xb') as fd:
        proc=subprocess.Popen(['adb','-d','shell','-T',src],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=err)
        try:
            done=0;progress=1<<30
            while data:=proc.stdout.read(4<<20):
                done+=len(data)
                check(done<=size,'overrun')
                h.update(data);fd.write(data)
                if done>=progress:
                    ram.log('rollback capture',round(done/size*100,1),'percent,',round(done/(time.monotonic()-started)/(1<<20),1),'MiB/s')
                    progress+=1<<30
            check(proc.wait(timeout=60)==0 and done==size,'short rollback capture')
            fd.flush();os.fsync(fd.fileno())
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
    check(not (out/'reader.stderr').stat().st_size,'unexpected reader diagnostic')
    guard()
    ram.log('verifying stream with a second independent read on the phone')
    check(shell(src+' | sha256sum',timeout=1800).split()[0]==h.hexdigest() and digest(out/'userdata.partial')==h.hexdigest(),'archive readback mismatch')
    guard()
    check(rescue.query('dd if='+DATA+' bs=4096 count=2 2>/dev/null')==(out/'superblocks.bin').read_bytes(),'superblocks changed during capture')
    (out/'userdata.partial').rename(dest)
    return h.hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--map-only',action='store_true')
    opt=ap.parse_args()
    ensure_private()
    lock=(PRIVATE/'ram.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    ARCHIVE.mkdir(mode=0o700,exist_ok=True)
    check(ARCHIVE.resolve()==ARCHIVE and not ARCHIVE.stat().st_mode&0o077,'private rollback path')
    run=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out=ARCHIVE/run;out.mkdir(mode=0o700)
    ram.log('offline recovery archive',run)
    rescue.android_guard()
    img,_=rescue.ramdisk()
    stock=ram.stock_for_boot()
    check('OKAY' in ram.fb(stock,'boot',img,timeout=70),'recovery boot')
    time.sleep(2);rescue.wait_recovery()
    check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and sum(rescue.check_gpt())==100,'unknown recovery target')
    try:
        fs,main=prep(out)
        spans=inspect(out,fs,main)
        result={'run':run,'partition_bytes':capacity(),'filesystem_bytes':fs,'metadata_bytes':main,'ranges':len(spans),
                'covered_bytes':sum(n for _,n in spans),'f2fs_dry_run':True,'unmounted':True,'block_readonly':True,'stream_verified':False}
        if not opt.map_only:
            expected=capture(out,spans)
            result['stream_verified']=True
            manifest={**result,'stream_sha256':expected,'ranges_sha256':digest(out/'ranges.bin'),'domain_sha256':digest(out/'domain.txt'),
                      'source':(ram.PRE/'.target').read_text(),'boot_sha256':digest(ram.PRE/'boot.img'),'metadata_sha256':digest(out/'superblocks.bin')}
            with (out/'manifest.json').open('x') as f:json.dump(manifest,f,indent=2);f.flush();os.fsync(f.fileno())
        guard()
        check(sum(rescue.check_gpt())==100,'post-archive GPT failed')
    finally:
        check(ram.from_phone(ram.run(['adb','-d','get-serialno'],5)) and rescue.sh('getprop ro.twrp.version'),'unexpected recovery state')
        subprocess.run(['adb','-d','reboot'],check=True,capture_output=True,timeout=20)
        time.sleep(3);ram.back()
    import gpt
    result['android_returned']=True
    result['post_run_gpt_ok']=len(gpt.capture())==6
    dest=ROOT/('evidence/p1/android-'+('map' if opt.map_only else 'archive')+'-'+run+'.json')
    dest.write_text(json.dumps(result,indent=2)+'\n')
    ram.log('archive stage complete',dest.name)
if __name__=='__main__':main()
