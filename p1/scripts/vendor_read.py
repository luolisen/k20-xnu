"""Preserve a verified, read-only vendor image for offline board configuration.

Enter only from a clean installed loader. No partition is mounted here.
The recovery session ends by observing the same installed boot package.
"""
import argparse,csv,json,os,re,shutil,struct,subprocess,tempfile
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from pack_ram import P
from ios_images import digest
from gpt import validate
import store_dev as dev,store_live as live,store_manage as manage,store_recovery as media
import recovery_archive as arc,rescue,ram
OUT=P/'private/board-config'
BLOCK=4096
PARTITIONS=('vendor','dsp','modem')

def geometry(partition='vendor'):
    check(partition in PARTITIONS,'only fixed firmware and vendor inputs')
    with (ROOT/'evidence/android-gpt.tsv').open() as f:
        row,=[r for r in csv.DictReader(f,delimiter='\t') if r['partition_name']==partition]
    d=row['lun'];node=row['linux_node']
    check(re.fullmatch('sd[a-f]',d) and node==d+row['index'] and row['index'].isdigit() and
          row['android_by_name_geometry_and_name']=='match' and int(row['logical_block_bytes'])==BLOCK,
          'vendor entry not verified')
    entry,=[x for x in json.loads((ROOT/'evidence/android-gpt-checks.json').read_bytes()) if x['lun']==d]
    f=PRIVATE/'pre-p1/gpt';m=json.loads((f/'manifest.json').read_bytes())
    def part(side):
        path=f/(d+'-'+side+'.bin')
        check(path.resolve()==path and digest(path)==m[path.name],'saved GPT changed')
        return path.read_bytes()
    (i,name,a,b),=[r for r in validate(part('head'),part('tail'),entry) if r[1]==partition]
    size=(b-a+1)*BLOCK
    check((i,a,b,size)==tuple(int(row[k]) for k in ('index','start_lba','end_lba_inclusive','size_bytes')) and
          0<size<=4<<30 and size%(1<<20)==0,'vendor partition mismatch')
    return node,a*8,size

def kind(head):
    check(len(head)==16384,'short volume prefix')
    if head[4096:4100]==struct.pack('<I',0x616c4467) or head[8192:8196]==struct.pack('<I',0x616c4467):return 'logical-container'
    if head[1024:1028]==struct.pack('<I',0xe0f5e1e2):return 'erofs'
    if head[1080:1082]==b'\x53\xef':return 'ext'
    if head[1024:1028]==struct.pack('<I',0xf2f52010):return 'f2fs'
    if (head[510:512]==b'\x55\xaa' and (head[54:62] in (b'FAT12   ',b'FAT16   ') or
            head[82:90]==b'FAT32   ') and int.from_bytes(head[11:13],'little') in (512,1024,2048,4096)):
        return 'fat'
    return 'unknown'

def acquire(folder,partition):
    check(folder.resolve()==folder and folder.is_dir() and not folder.stat().st_mode&0o077,'private folder required')
    node,start,size=geometry(partition);ref='/dev/block/'+node
    check(arc.shell('readlink -f /dev/block/bootdevice/by-name/'+partition)==ref and
          arc.shell('cat /sys/class/block/'+node+'/start; blockdev --getsize64 '+ref+'; blockdev --getss '+ref).split()
          ==[str(start),str(size),str(BLOCK)],'live vendor range mismatch')
    mounts=arc.shell('cat /proc/mounts').splitlines()
    check(not any((partition=='vendor' and line.split()[1] in ('/vendor','/vendor_root')) or line.split()[0]==ref for line in mounts),
          'vendor already mounted')
    arc.shell('blockdev --setro '+ref)
    check(arc.shell('blockdev --getro '+ref)=='1','vendor is writable')
    head=rescue.query('dd if='+ref+' bs=4096 count=4 2>/dev/null')
    fs=kind(head)
    ram.log('verified',partition,'geometry, filesystem',fs,'bytes',size)
    if partition!='vendor' and fs not in ('ext','erofs','fat'):
        return dict(filesystem=fs,skipped=True,reason='unrecognized firmware volume format',bytes=0)
    check(fs in ('ext','erofs','logical-container','fat'),'unexpected vendor format, no full copy')
    before=arc.shell('sha256sum '+ref,180).split()[0]
    check(re.fullmatch('[0-9a-f]{64}',before),'vendor checksum')
    target=folder/(partition+'.img')
    if not target.exists():
        with tempfile.TemporaryDirectory(prefix='.vendor-',dir=folder) as work:
            tmp=Path(work)/(partition+'.img')
            with tmp.open('xb') as out:
                cmd='dd if='+ref+' bs=1048576 count='+str(size>>20)+' 2>/dev/null'
                ram.log('reading',partition,'as a fixed-length stream')
                reply=subprocess.run(['adb','-d','shell','-T',cmd],stdin=subprocess.DEVNULL,
                                     stdout=out,stderr=subprocess.PIPE,timeout=480)
                out.flush();os.fsync(out.fileno())
            check(reply.returncode==0 and not reply.stderr and tmp.stat().st_size==size and digest(tmp)==before,
                  f'{partition} transfer mismatch, status {reply.returncode}, received {tmp.stat().st_size} bytes')
            with tmp.open('rb') as f:check(f.read(16384)==head,'vendor header mismatch')
            check(not target.exists() and not target.is_symlink(),'archive conflict')
            tmp.rename(target)
    check(target.resolve()==target and target.is_file() and target.stat().st_size==size and
          digest(target)==before==arc.shell('sha256sum '+ref,180).split()[0] and
          arc.shell('blockdev --getro '+ref)=='1','vendor readback mismatch')
    ram.log(partition,'image and independent readbacks verified')
    return dict(filesystem=fs,bytes=size,sha256=before,block_read_only=True,device_contents_written=False)

def fetch(package,previous):
    import store_accept
    lock=media.scoped()
    state=dev.last(package)
    check(store_accept.discover()[1][-1]==previous,'not the most recent installed session')
    record=live.summary(PRIVATE/'runs'/previous)
    live.verify_start(record);live.clean_stop(record)
    check(record['package']==package and record['no_host_payload'],'wrong last boot')
    size=sum(geometry(p)[2] for p in PARTITIONS)
    check(OUT.parent.resolve()==OUT.parent and not OUT.parent.stat().st_mode&0o077 and
          shutil.disk_usage(OUT.parent).free>=size+(2<<30),'private external storage required')
    OUT.mkdir(exist_ok=True,mode=0o700)
    check(OUT.resolve()==OUT and not OUT.stat().st_mode&0o077 and not (OUT/'vendor.json').exists() and
          not (ROOT/'evidence/p1/vendor-read.json').exists(),
          'existing capture or unsafe folder')
    live.maintenance(package)
    media.prepare_installed(package)
    media.active_record(package)
    heads=media.headers();protected=media.backup_protected()
    try:
        metadata=acquire(OUT,'vendor')
        metadata['firmware']={}
        for part in ('dsp','modem'):
            metadata['firmware'][part]=acquire(OUT,part)
    except Exception as error:
        ram.log('board configuration read interrupted',type(error).__name__,str(error)[:150])
        raise
    finally:
        media.same_recovery()
        check(media.headers()==heads and media.backup_protected()==protected and sum(rescue.check_gpt())==100 and
              arc.shell('sha256sum /dev/block/bootdevice/by-name/recovery',90).split()[0]==digest(ram.PRE/'recovery.img'),
              'unexpected change during read')
        if 'metadata' in locals():
            metadata.update(operation=state['operation'],package=package,verified_luns=6,protected_unchanged=len(protected),
                            recovery_unchanged=True,hfsx_headers_preserved=True)
            media.write_json(OUT/'vendor.json',metadata)
            media.write_json(ROOT/'evidence/p1/vendor-read.json',metadata)
        ram.log('read-only inspection finished, returning to installed package')
        manage.launch(package,record['data'][1])

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--from-idle',nargs=2,metavar=('PACKAGE','LAST_BOOT'))
    a=ap.parse_args()
    if not a.from_idle:print('offline, verified saved vendor geometry',geometry())
    else:
        check(all(re.fullmatch(r'\d{8}T\d{6}Z',k) for k in a.from_idle),'expected package and last boot IDs')
        fetch(*a.from_idle)
