"""Exercise the exact source for install, update, boot swap and rescue
against same-size local sparse files. Record no device-specific bytes.
"""
import argparse,os,sys,tempfile,json,time,secrets,shutil,subprocess,hashlib,runpy
from pathlib import Path
from snapshot import ROOT,PRIVATE,check
from ios_images import digest
from ram import PRE,log
import store_package,store_transfer as tx
from store_layout import STORE,BLK,MIB,GIB,DATA,TAIL,board_layout,private,fsck,transfer
from store_slot import activation
from pack_ram import P
def projected_ranges(offset,length,*groups):
    """Union of archived Android and initialized HFSX pages in the data area."""
    check(offset>=0 and length>0 and not (offset|length)%BLK,'projection geometry')
    spans=[]
    for group in groups:
        for pos,n in group:
            check(pos>=0 and n>0 and not (pos|n)%BLK,'projection span')
            start=max(offset,pos);end=min(offset+length,pos+n)
            if end>start:spans.append((start,end))
    merged=[]
    for a,b in sorted(spans):
        if merged and a<=merged[-1][1]:
            merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:merged.append((a,b))
    check(merged and merged[0][0]==offset and merged[-1][1]==offset+length,'both headers required')
    return [(a,b-a) for a,b in merged]
def build_tools(jobs,d):
    code=secrets.token_hex(16)
    d.mkdir(mode=0o700)
    return [(tx.compile_job(j,d,code,True),tx.compile_job(j,d,code,False)) for j in jobs]
def report_file(run,rollback):
    return STORE/run/('replayed-'+rollback+'.json')
def replay(run,rollback,update=None):
    private()
    layout=board_layout()
    root,meta=store_package.verify(run)
    setup=tx.package_jobs(root,meta,True)
    rescue=tx.rollback_jobs(rollback)
    secondary=None
    if update:
        dest,child=store_package.verify(update)
        check(child['parent']==run and child['record']['slot']==1 and child['record']['generation']==2 and
              child['record']['store_id']==meta['record']['store_id'],'incompatible upgrade')
        secondary=tx.package_jobs(dest,child)
    check(shutil.disk_usage(STORE).free>rescue[0].size+25*GIB,'insufficient scratch space')
    log('FileVault replay, partition and boot images only')
    with tempfile.TemporaryDirectory(prefix='store-replay-',dir=STORE) as tmp:
        tmp=Path(tmp)
        img=tmp/'userdata.bin';boot=tmp/'boot.bin';vol=STORE/('replay-'+secrets.token_hex(8)+'.hfsx')
        with img.open('xb') as f:f.truncate(layout.size)
        shutil.copyfile(PRE/'boot.img',boot)
        def target(j):return boot if j.target=='boot' else img
        def sample(p,off,n):
            with p.open('rb') as f:f.seek(off);b=f.read(n);check(len(b)==n,'short read');return b
        def check_blobs(jobs):
            for j in jobs:check(transfer(target(j),j.spans)==j.sha256,'job damaged '+j.name)
        orig=build_tools(rescue,tmp/'android')
        for j,(exe,_) in zip(rescue,orig):tx.replay_job(j,exe,target(j))
        check_blobs(rescue)
        check(digest(boot)==digest(PRE/'boot.img'),'initial boot')
        before=sample(img,layout.size-TAIL,TAIL)
        gaps=[(2*BLK,4096),(4*GIB-4096,4096),(4*GIB+2*BLK,4096),(DATA-4096,4096),
              (DATA+layout.data_length,4096),(layout.size-BLK,BLK)]
        guard=transfer(img,gaps)
        def apply(jobs,folder):
            tools=build_tools(jobs,tmp/folder)
            for j,(exe,_) in zip(jobs,tools):
                tx.replay_job(j,exe,target(j))
                check(transfer(img,gaps)==guard and sample(img,layout.size-TAIL,TAIL)==before,'boundary spill')
            check_blobs(jobs)
        apply(tx.install_order(setup),'initial')
        # Preserve all known residual bytes between the sparse seed ranges.
        # Performing fsck on the seed alone would miss stale F2FS metadata.
        projection=projected_ranges(DATA,layout.data_length,rescue[0].spans,setup[1].spans)
        projected_bytes=sum(n for _,n in projection)
        check(projected_bytes<=rescue[0].size+setup[1].size,'projected data size')
        try:
            with vol.open('xb') as f:
                f.truncate(layout.data_length)
                var_sha=transfer(img,projection,f,-DATA)
                f.flush();os.fsync(f.fileno())
            check(transfer(vol,[(p-DATA,n) for p,n in projection])==var_sha,'wrong data projection')
            fsck(vol,layout)
        finally:
            vol.unlink(missing_ok=True)
            vol.with_name(vol.name+'.fsck').unlink(missing_ok=True)
        if secondary:
            apply(secondary,'update')
            check_blobs(setup[:-1])
            tx.replay_job(setup[-1],tx.compile_job(setup[-1],tmp,secrets.token_hex(16),True),boot)
            check_blobs(setup)
            check_blobs(secondary[:-1])
            check(transfer(img,projection)==var_sha,'data changed during upgrade/revert')
        for j,(exe,_) in zip(rescue,orig):tx.replay_job(j,exe,target(j))
        check_blobs(rescue)
        checker=P/'tools/f2fs-audit/fsck.f2fs'
        runcheck=subprocess.run([checker,'--dry-run','--no-kernel-check','-f',img],cwd=tmp,stdin=subprocess.DEVNULL,capture_output=True,timeout=300)
        body=runcheck.stdout+runcheck.stderr
        (root/'restored-f2fs.log').write_bytes(body)
        check(runcheck.returncode==0 and body.count(b'[Ok..]')>=8 and not tx.re.search(rb'\[(Fail|FIX|ASSERT|ERROR)',body,tx.re.I),'restored F2FS requires inspection')
        checkmap=runpy.run_path(str(ROOT/'p1/scripts/audit-archive.py'))['check_map']
        checkmap((tmp/'verified.sit').read_bytes(),rescue[0].spans,json.loads((rescue[0].file.parent/'manifest.json').read_text())['metadata_bytes'])
        check_blobs(rescue)
        report=dict(package=run,rollback=rollback,upgrade=update,ordinary_files_only=True,install_order=[j.name for j in tx.install_order(setup)],bytes=layout.size,boot_bytes=boot.stat().st_size,
                    system_bytes=setup[0].size,initial_hfsx_written=setup[1].size,seed_fsck=True,boundaries=True,unchanged_tail_bytes=TAIL,
                    projected_data_bytes=projected_bytes,projected_android_residue_bytes=projected_bytes-setup[1].size,
                    projected_fsck=True,projection_preserved=bool(secondary),
                    alternate_slot_and_revert=bool(update),rollback_bytes=rescue[0].size,rollback_ranges=len(rescue[0].spans),
                    restored_f2fs_check=True,restored_allocated_blocks_missing=0,restored_boot_and_stream_hashes=True,device_written=False)
        binding=dict(**report,package_sha256=digest(root/'package.json'),rollback_sha256=digest(rescue[0].file.parent/'manifest.json'),
                     upgrade_sha256=digest(dest/'package.json') if update else None,
                     writer_sha256=digest(ROOT/'p1/src/store-transfer.c'),transport_sha256=digest(ROOT/'p1/scripts/store_transfer.py'))
        report_file(run,rollback).write_text(json.dumps(binding,indent=2)+'\n')
        (ROOT/f'evidence/p1/store-replay-{run}-{rollback}.json').write_text(json.dumps(report,indent=2)+'\n')
        log('full ordinary-file installation and recovery replay PASS')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('package');ap.add_argument('rollback');ap.add_argument('--update')
    a=ap.parse_args()
    replay(a.package,a.rollback,a.update)
