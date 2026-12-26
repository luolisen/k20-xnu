"""Resume only a known, incomplete local-store transaction from verified TWRP.
No free-form block address or replacement digest is accepted. The original
plan, order, protected hashes, complete operations and old/new boot pages
must be independently reproducible before opening the first write channel.
"""
import argparse,hashlib,json,os,re,secrets
from pathlib import Path
import ram,rescue,store_manage as mg,store_recovery as media,store_package as pkg
import store_transfer as tx,recovery_archive as arc,store_freeze as freeze
from store_layout import STORE,BLK
from ios_images import digest
from snapshot import check
from ram import PRE,log

def valid_id(v):
    check(isinstance(v,str) and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',v),'invalid operation id')
    return v

def boot_stage(jobs,i,pending):
    k,=[n for n,j in enumerate(jobs) if j.name=='boot']
    return 'after' if k<i else 'writing' if k==i and pending else 'before'

def boot_match(actual,old,new,stage):
    # The controller writes whole aligned blocks. A torn page or unknown
    # content is never automatically overwritten following power loss.
    check(len(actual)>0 and len(actual)==len(old)==len(new) and len(actual)%BLK==0,'boot length')
    if stage=='before':check(actual==old,'old boot not intact');return 'original'
    if stage=='after':check(actual==new,'verified boot changed');return 'new'
    check(stage=='writing','bad boot state')
    if actual==new:return 'new'
    if actual==old:return 'original'
    for i in range(0,len(old),BLK):
        check(actual[i:i+BLK] in (old[i:i+BLK],new[i:i+BLK]),'unknown bytes in interrupted boot')
    return 'partial'

def latest(operation):
    root=STORE/'operations';d=root/valid_id(operation)
    check(d.resolve()==d and d.is_dir() and d.stat().st_uid==os.getuid() and not d.stat().st_mode&0o077,'operation path')
    for f in root.glob('*/journal.json'):
        check(f.parent.name<=operation,'a newer transaction exists')
    m=mg.load(d/'journal.json')
    check(m['operation']==operation and m['source']==(PRE/'.target').read_text() and 'completed' not in m,'wrong or completed journal')
    return d,m

def reconstruct(operation):
    d,m=latest(operation)
    action=m['action'];name=valid_id(m['package']);archive=valid_id(m['rollback'])
    b=m['baseline']
    check(isinstance(b,dict) and set(b['protected'])==set(media.PROTECTED) and
          all(re.fullmatch(r'[a-f0-9]{64}',v) for v in b['protected'].values()),'missing original partition hashes')
    frozen=mg.session_state(name,archive)
    root,meta=pkg.verify(name)
    old=PRE/'boot.img'
    if action=='install':
        check(not m['previous'] and frozen['operation']==operation and frozen['package']==name and
              frozen['upgrade']==valid_id(b['upgrade']),'different final recovery session')
        freeze.verify_replay(name,archive,b['upgrade'])
        jobs=mg.install_ready(name,b['upgrade'])
        tx.rollback_jobs(archive)
        check(b['protected']==mg.load(arc.ARCHIVE/archive/'protected/verification.json')['hashes'],'different protected snapshot')
    elif action in ('select','update','refresh'):
        prior,pm=pkg.verify(valid_id(m['previous']))
        mg.verify_pair(pm,meta,action!='select')
        old=prior/'boot.padded'
        _,jobs=mg.update_plan(action,tx.package_jobs(root,meta))
        if action=='refresh':
            reuse=b['reused_system']
            _,inactive=pkg.verify(valid_id(reuse['package']),False)
            check(reuse==mg.reuse_proof(pm,meta,inactive),'changed reuse proof')
    else:
        check(action=='restore' and not m['previous'],'unknown action')
        jobs=tx.rollback_jobs(archive)
        old=root/'boot.padded'
        check(b['protected']['metadata']==mg.load(arc.ARCHIVE/archive/'protected/verification.json')['hashes']['metadata'],'changed Android metadata')
    i,pending=media.Journal.progress(m,jobs)
    new,=[j.file for j in jobs if j.name=='boot']
    check(digest(old)!=digest(new),'ambiguous boot transition')
    return d,m,jobs,i,pending,old,new

def inspect(plan):
    d,m,jobs,i,pending,old,new=plan
    b=m['baseline'];action=m['action']
    arc.guard(False)
    info=rescue.read_recovery_state()
    check(info['same_usb_identity'] and info['tmp_filesystem']=='tmpfs' and info['memory_mib']>=1536 and
          info['recovery_matches_backup'],'different recovery')
    if '/data' in info['mounts']:
        check(info['mounts']['/data']=='f2fs' and action in ('install','restore'),'mounted data volume')
        arc.shell('sync; twrp unmount data >/dev/null 2>&1 || true',90)
        if any(line.split()[1]=='/data' for line in arc.shell('cat /proc/mounts').splitlines()):arc.shell('umount /data',70)
    media.fresh_workspace()
    raw=rescue.query('cat '+media.BOOT,180)
    check(hashlib.sha256(raw).hexdigest()==info['observed_boot_sha256'],'boot changed during recovery inspection')
    kind=boot_match(raw,old.read_bytes(),new.read_bytes(),boot_stage(jobs,i,pending))
    check(media.backup_protected()==b['protected'],'protected partition changed')
    if action!='restore':check(media.guards()==tuple(b['guards']),'changed guard area')
    if action in ('update','select','refresh'):
        media.active_record(m['previous'])
        check(media.headers()==b['headers'],'data changed during update')
        if action in ('select','refresh'):
            base,meta=pkg.verify(m['package'],False)
            if action=='select':media.active_record(m['package'])
            else:
                old_record=pkg.location(b['reused_system']['package'])/'activation.bin'
                (off,n),=jobs[0].spans
                state='after' if i else 'writing' if pending else 'before'
                boot_match(media.read_blocks(off//BLK,n//BLK),old_record.read_bytes(),
                           (base/'activation.bin').read_bytes(),state)
            readers,_=mg.update_plan(action,tx.package_jobs(base,meta))
            for p in media.programs(readers,d/('verify-alt-'+secrets.token_hex(6)),True):p.verify()
    if action=='install':
        m0=media.read_blocks(0,2);p0=(d/'superblocks.bin').read_bytes()
        check(p0==(arc.ARCHIVE/m['rollback']/'superblocks.bin').read_bytes(),'frozen headers changed')
        stage='before' if i<3 or (i==3 and not pending) else 'writing' if i==3 else 'after'
        boot_match(m0,p0,jobs[3].file.read_bytes(),stage)
        if i<=1 and not (i==1 and pending):
            # Before conversion starts, stale Android backups must not be used.
            media.programs(tx.rollback_jobs(m['rollback'])[:1],d/('verify-original-'+secrets.token_hex(6)),True)[0].verify()
    for prog in media.programs(jobs[:i],d/('verify-'+secrets.token_hex(6)),True):prog.verify()
    if action=='restore' and i>0:mg.check_restored(d,m['rollback'])
    if action=='install' and i>=3:media.headers()
    media.same_recovery()
    log('interrupted',action,'verified prefix',i,'pending',pending,'boot readback',kind)
    return kind

def resume(operation,write):
    plan=reconstruct(operation)
    d,m,jobs,i,pending,old,new=plan
    stage=inspect(plan)
    if not write:return
    # Never replay the seed once activation has begun. Verify the old data
    # just as the original installer did, including every completed write.
    action=m['action'];b=m['baseline'];archive=m['rollback'];name=m['package']
    tools=media.programs(jobs[i:],d/('continue-'+secrets.token_hex(6)))
    check(media.backup_protected()==b['protected'] and sum(rescue.check_gpt())==100,'changed recovery targets')
    txn=media.Journal.reopen(d/'journal.json',m,jobs)
    for t in tools:
        if t.job.name=='boot':
            if action=='restore':mg.check_restored(d,archive)
            if action in ('select','update','refresh'):
                media.active_record(m['previous']);media.active_record(name)
                check(media.headers()==b['headers'],'changed data before switch')
        if t.job.name=='record' and action=='install':media.headers()
        if action!='restore':check(media.guards()==tuple(b['guards']),'changed bounds')
        t.apply(txn)
    if action=='restore':mg.check_restored(d,archive)
    mg.finish(d,txn,action,name,archive,b['protected'],tuple(b['guards']) if action!='restore' else None,b.get('headers'))
    if action=='restore':media.android_return()
    else:mg.launch(name,0 if action=='install' else None)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['plan','inspect','resume']);ap.add_argument('operation')
    a=ap.parse_args();lock=media.scoped()
    if a.action=='plan':
        _,m,jobs,i,pending,_,_=reconstruct(a.operation)
        log(m['action'],'verified',i,'of',len(jobs),'in flight',pending,'boot',boot_stage(jobs,i,pending))
    else:resume(a.operation,a.action=='resume')
