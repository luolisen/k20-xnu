"""Make a current, write-protected rollback set during the install recovery.
Never reboot, change the boot partition or remount the filesystem here.
"""
import json,os,re,runpy,shutil,sys
from snapshot import PRIVATE,ROOT,check
from ram import PRE,log
from ios_images import digest
from store_layout import GIB,STORE,board_layout
from store_recovery import stamp,write_json,same_recovery,read_blocks,backup_protected
import recovery_archive as arc,rescue,store_replay,store_transfer as tx,store_package
def verify_replay(package,archive,second):
    base=store_package.location(package)
    p=store_replay.report_file(package,archive)
    check(p.resolve()==p and p.is_file() and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o077,'missing protected replay')
    r=json.loads(p.read_text())
    check(r['package']==package and r['rollback']==archive and r['upgrade']==second and
          r['package_sha256']==digest(base/'package.json') and r['rollback_sha256']==digest(arc.ARCHIVE/archive/'manifest.json') and
          r['upgrade_sha256']==digest(store_package.location(second)/'package.json') and
          r['writer_sha256']==digest(ROOT/'p1/src/store-transfer.c') and
          r['transport_sha256']==digest(ROOT/'p1/scripts/store_transfer.py') and
          r['install_order']==['boot','system','seed','record'] and r['seed_fsck'] and r['boundaries'] and
          r.get('projected_fsck') and r.get('projection_preserved') and
          r['projected_data_bytes']>=r['initial_hfsx_written'] and
          r['projected_android_residue_bytes']==r['projected_data_bytes']-r['initial_hfsx_written'] and
          r['alternate_slot_and_revert'] and r['restored_f2fs_check'] and r['restored_allocated_blocks_missing']==0 and
          r['restored_boot_and_stream_hashes'] and not r['device_written'] and r['bytes']==arc.capacity(),'replay does not match planned installation')
    return r
def freeze(d,package,second,fs,main):
    now=stamp()
    out=arc.ARCHIVE/now
    check(arc.ARCHIVE.resolve()==arc.ARCHIVE and not arc.ARCHIVE.stat().st_mode&0o077,'unsafe rollback root')
    out.mkdir(mode=0o700)
    log('saving final offline recovery set',now)
    write_json(d/'freeze.json',dict(rollback=now,package=package,upgrade=second))
    same_recovery()
    first=(d/'superblocks.bin').read_bytes()
    check(read_blocks(0,2)==first and arc.geometry(first,arc.capacity())==(fs,main),'changed Android filesystem')
    (out/'superblocks.bin').write_bytes(first)
    before=backup_protected(out/'protected')
    spans=arc.inspect(out,fs,main)
    total=sum(n for _,n in spans)
    check(shutil.disk_usage(out).free>total*2+30*GIB,'not enough free FileVault capacity')
    sig=arc.capture(out,spans)
    info=dict(run=now,partition_bytes=arc.capacity(),filesystem_bytes=fs,metadata_bytes=main,ranges=len(spans),covered_bytes=total,
              f2fs_dry_run=True,unmounted=True,block_readonly=True,stream_verified=True)
    rec=dict(**info,stream_sha256=sig,ranges_sha256=digest(out/'ranges.bin'),domain_sha256=digest(out/'domain.txt'),
             source=(PRE/'.target').read_text(),boot_sha256=digest(PRE/'boot.img'),metadata_sha256=digest(out/'superblocks.bin'))
    write_json(out/'manifest.json',rec)
    write_json(ROOT/f'evidence/p1/android-archive-{now}.json',dict(**info,final_recovery=True,protected_count=len(before)))
    same_recovery()
    runpy.run_path(str(ROOT/'p1/scripts/audit-archive.py'))['run_audit'](now)
    store_replay.replay(package,now,second)
    verify_replay(package,now,second)
    same_recovery()
    check(read_blocks(0,2)==first and sum(rescue.check_gpt())==100,'offline geometry changed during replay')
    check(arc.shell(f'{arc.TMP}/reader {arc.TMP}/ranges.bin {arc.DATA} | sha256sum',1800).split()[0]==sig,'archive no longer current')
    check(arc.shell('sha256sum /dev/block/sde49',80).split()[0]==rec['boot_sha256'] and
          before==backup_protected(),'other input partitions changed during replay')
    write_json(out/'frozen.json',dict(operation=d.name,package=package,upgrade=second,rollback=now,
               checked=stamp(),manifest=digest(out/'manifest.json'),audit=digest(out/'audit.json'),
               recovery_id=arc.shell('cat /proc/sys/kernel/random/boot_id')))
    log('offline archive, source recheck, local restore, installation, upgrade and rescue replay passed',now)
    return now,before
